"""Read back free-surface caches. No reference to a previous mill result."""

from __future__ import annotations

from math import dist, fsum, hypot, isclose, isfinite, log, sqrt

from .cg_fluid import (
    CFL_LIMIT,
    COMPRESSION_LIMIT,
    FPS,
    RHO,
    SCHEMA,
    SOUND,
    ZERO,
    Case,
    G,
    Liquid,
    grid,
    integrate,
    surface,
)
from .mill_3d import STIFFNESS, _charge
from .mill_surface import _fragments


def config(doc):
    if (
        doc["schema"] != SCHEMA
        or doc["calibrated"] is not False
        or doc["fps"] != FPS
        or (doc["x"], doc["z"], doc["bed"]) != grid()
        or not 0 < doc["dx"] <= 1
    ):
        raise ValueError("Wrong mesh, timebase or cache type")
    n = round(1 / doc["dx"])
    case = Case(
        frames=len(doc["frames"]),
        across=n,
        dem_hz=doc["step_hz"],
        wall_factor=doc.get("wall_factor", 1.0),
        contact_factor=doc.get("contact_factor", 1.0),
        **{
            name: doc[name]
            for name in (
                "seed",
                "drag",
                "buoyancy",
                "fluid_hz",
                "level",
                "omega",
                "strain",
            )
        },
    )
    if doc["dx"] != 1 / n:
        raise ValueError("Inexact particle spacing")
    return case


def _point(coords):
    if len(coords) != 3 or not all(
        type(x) in (float, int) and isfinite(x) for x in coords
    ):
        raise ValueError("Invalid coordinates")
    return tuple(coords)


def restore(case, row):
    """Restore physical state, excluding cumulative diagnostic counters."""
    grains, links = _charge(case.seed)
    for i, (g, p) in enumerate(zip(grains, row["particles"], strict=True)):
        ref = g.row(i)
        if any(p[k] != ref[k] for k in ("id", "cluster", "kind", "mass", "r")):
            raise ValueError("Body identity drift")
        g.p = _point([p[k] for k in "xyz"])
        g.v = _point([p["v" + k] for k in "xyz"])
        if hypot(*g.p[:2]) + g.r > 1.025 or abs(g.p[2]) + g.r > 0.525:
            raise ValueError("Invalid DEM wall penetration")
    active = {tuple(b) for b in row["bonds"]}
    if len(active) != len(row["bonds"]) or not active <= links.keys():
        raise ValueError("Invented or repeated bond")
    liquid = Liquid(case)
    if len(liquid.p) != len(row["fluid"]):
        raise ValueError("Liquid sample loss")
    for i, entry in enumerate(row["fluid"]):
        if len(entry) != 7:
            raise ValueError("Invalid fluid state")
        p = _point(entry[:3])
        if (
            hypot(*p[:2]) > 1 - 0.5 * liquid.dx + 1e-12
            or abs(p[2]) > 0.5 - 0.5 * liquid.dx + 1e-12
        ):
            raise ValueError("Escaped fluid")
        liquid.p[i] = p
        liquid.v[i] = _point(entry[3:6])
    liquid.rebuild()
    if liquid.state() != row["fluid"] or surface(liquid) != row["y"]:
        raise ValueError("Density or rendering envelope differs from samples")
    return grains, {b: d for b, d in links.items() if b in active}, liquid


def restart(doc, index):
    """Resume one frame and compare bodies, liquid, bond topology and events."""
    case = config(doc)
    if type(index) is not int or not 0 <= index < case.frames - 1:
        raise ValueError("No following frame")
    start, end = doc["frames"][index : index + 2]
    grains, bonds, liquid = restore(case, start)
    events = []
    integrate(case, liquid, grains, bonds, index * (case.dem_hz // FPS), ZERO, events)
    if (
        [g.row(i) for i, g in enumerate(grains)] != end["particles"]
        or liquid.state() != end["fluid"]
        or [list(b) for b in bonds] != end["bonds"]
        or surface(liquid) != end["y"]
        or events != [e for e in doc["events"] if start["t"] <= e["t"] < end["t"]]
    ):
        raise ValueError("Frame differs after restart")
    return index + 1


def audit(doc):
    """Recompute mass, impulse balance, bond history and topology from cache."""
    case = config(doc)
    initial, links = _charge(case.seed)
    ref_mass = fsum(g.mass for g in initial)
    initial_state = doc["frames"][0]
    if (
        initial_state["particles"] != [g.row(i) for i, g in enumerate(initial)]
        or initial_state["fluid"] != Liquid(case).state()
    ):
        raise ValueError("Initial state mismatch")
    events = doc["events"]
    last = -1
    for event in events:
        t = event["t"]
        elongation = event["elongation"]
        pair = tuple(event["pair"])
        if not (
            last <= t
            and 0 <= t < (case.frames - 1) / FPS
            and round(t * case.dem_hz) / case.dem_hz == t
            and pair in links
            and case.strain < elongation < 1
            and isclose(
                0.5 * STIFFNESS * (links[pair] * elongation) ** 2,
                event["released_j"],
                rel_tol=1e-10,
            )
        ):
            raise ValueError("Bad event time, strain or energy")
        last = t
    active = set(links)
    j = 0
    max_error = 0.0
    observed_ratio = observed_cfl = 0.0
    initial_p = tuple(fsum(g.mass * g.v[k] for g in initial) for k in range(3))
    for index, row in enumerate(doc["frames"]):
        if row["t"] != index / FPS:
            raise ValueError("Wrong timestamp")
        while j < len(events) and events[j]["t"] < row["t"]:
            pair = tuple(events[j]["pair"])
            if pair not in active:
                raise ValueError("Repeated fracture")
            active.remove(pair)
            j += 1
        grains, bonds, liquid = restore(case, row)
        observed_ratio = max(observed_ratio, max(liquid.rho) / RHO)
        observed_cfl = max(
            observed_cfl,
            (SOUND + max(hypot(*v) for v in liquid.v)) * liquid.dt / liquid.dx,
        )
        if (
            active != bonds.keys()
            or row["components"] != _fragments(row)
            or not isclose(
                fsum(a["kg"] for a in row["components"]),
                fsum(g.mass for g in grains if g.cluster >= 0),
            )
        ):
            raise ValueError("Topology or aggregate mass drift")
        ext = _point(row["external_ns"])
        fluid_p = liquid.momentum()
        delta = tuple(
            fsum(g.mass * g.v[k] for g in grains) + fluid_p[k] - initial_p[k] - ext[k]
            for k in range(3)
        )
        max_error = max(max_error, hypot(*delta))
        if max_error > 1e-6 or dist(_point(row["residual_ns"]), delta) > 1e-9:
            raise ValueError("External impulse ledger mismatch")
    # Only endpoint states are cached. A recorded substep peak may be larger,
    # but cannot be smaller than a visible state or exceed a solver tripwire.
    cfl = doc["stats"]["max_cfl"]
    ratio = doc["stats"]["max_density_ratio"]
    if not (
        type(cfl) in (int, float)
        and type(ratio) in (int, float)
        and observed_cfl - 1e-12 <= cfl < CFL_LIMIT
        and observed_ratio - 1e-12 <= ratio <= COMPRESSION_LIMIT
    ):
        raise ValueError("Impossible SPH stability extrema")
    metrics = {
        "fluid_samples": len(liquid.p),
        "liquid_mass_kg": len(liquid.p) * liquid.mass,
        "solid_mass_kg": ref_mass,
        "broken": j,
        "remaining": len(active),
        "released_j": fsum(e["released_j"] for e in events),
        "fragments": len(row["components"]),
    }
    if any(doc["stats"][k] != v for k, v in metrics.items()) or not isclose(
        doc["stats"]["max_impulse_error_ns"], max_error, abs_tol=1e-9
    ):
        raise ValueError("Summary mismatch")
    return {**metrics, "max_readback_residual_ns": max_error, "frames": case.frames}


def compare(base, other):
    """Temporal and spatial sensitivity or controlled feedback contrast."""
    a, b = config(base), config(other)
    if any(
        getattr(a, k) != getattr(b, k) for k in ("frames", "seed", "level", "omega")
    ):
        raise ValueError("Mismatched initial conditions")
    if a.contact_factor != b.contact_factor:
        changes = ("contact_factor",)
    elif a.wall_factor != b.wall_factor:
        changes = ("wall_factor",)
    elif a.dem_hz != b.dem_hz:
        changes = ("dem_hz",)
    elif a.across != b.across:
        changes = ("across",)
    elif a.fluid_hz != b.fluid_hz:
        changes = ("fluid_hz",)
    elif a.strain != b.strain:
        changes = ("strain",)
    else:
        changes = ("drag", "buoyancy")
    if any(
        getattr(a, k) != getattr(b, k)
        for k in (
            "wall_factor",
            "contact_factor",
            "dem_hz",
            "across",
            "fluid_hz",
            "strain",
            "drag",
            "buoyancy",
        )
        if k not in changes
    ):
        raise ValueError("Confounded contrast")
    solids = []
    flow = []
    tops = []
    for left, right in zip(base["frames"], other["frames"], strict=True):
        if left["t"] != right["t"]:
            raise ValueError("Unaligned timestamps")
        for g, f in zip(left["particles"], right["particles"], strict=True):
            if g["id"] != f["id"]:
                raise ValueError("Unexpected particle order")
            solids.append(fsum((g[k] - f[k]) ** 2 for k in "xyz"))
        if a.across == b.across:
            for f, g in zip(left["fluid"], right["fluid"], strict=True):
                flow.append(dist(f[3:6], g[3:6]) ** 2)
        for lrow, rrow in zip(left["y"], right["y"], strict=True):
            tops.extend((x - y) ** 2 for x, y in zip(lrow, rrow, strict=True))
    return {
        "vary": list(changes),
        "solid_trajectory_rms_m": sqrt(fsum(solids) / len(solids)),
        "fluid_velocity_rms_m_s": sqrt(fsum(flow) / len(flow)) if flow else None,
        "surface_envelope_rms_m": sqrt(fsum(tops) / len(tops)),
        "liquid_mass_change_kg": other["stats"]["liquid_mass_kg"]
        - base["stats"]["liquid_mass_kg"],
        "broken_delta": other["stats"]["broken"] - base["stats"]["broken"],
    }


def diagnostics(doc):
    """Readback at output times; do not infer work of the rotating liner."""
    case = config(doc)
    m = RHO * doc["dx"] ** 3
    nominal = len(doc["frames"][0]["fluid"]) * m / RHO
    measures = []
    for row in doc["frames"]:
        fluid = row["fluid"]
        solid = row["particles"]
        rho = [f[6] for f in fluid]
        envelope = (
            fsum(
                y - b
                for strip in row["y"]
                for y, b in zip(strip, doc["bed"], strict=True)
            )
            / 24**2
        )
        kinetic = 0.5 * (
            fsum(m * hypot(*f[3:6]) ** 2 for f in fluid)
            + fsum(g["mass"] * hypot(g["vx"], g["vy"], g["vz"]) ** 2 for g in solid)
        )
        potential = G * (
            fsum(m * (f[1] + 1) for f in fluid)
            + fsum(g["mass"] * (g["y"] + 1) for g in solid)
        )
        # Specific elastic energy is the integral of p/rho^2 from rho_0.
        compression = (
            m * SOUND**2 * fsum(log(r / RHO) + RHO / r - 1 for r in rho if r > RHO)
        )
        xyz = [tuple(p[k] for k in "xyz") for p in solid]
        active = {tuple(link) for link in row["bonds"]}
        contact = 0.0
        for i, g in enumerate(solid):
            x, y, z = xyz[i]
            contact += case.wall_factor * max(0.0, hypot(x, y) + g["r"] - 1) ** 2
            contact += max(0.0, abs(z) + g["r"] - 0.5) ** 2
            for j in range(i):
                gap = dist(xyz[i], xyz[j]) - g["r"] - solid[j]["r"]
                if gap < 0 or (j, i) in active:
                    contact += (
                        gap * gap * (1 if (j, i) in active else case.contact_factor)
                    )
        strain = 0.5 * STIFFNESS * contact
        measures.append(
            {
                "t": row["t"],
                "kinetic_j": kinetic,
                "potential_j": potential,
                "compression_j": compression,
                "spring_j": strain,
                "stored_j": kinetic + potential + compression + strain,
                "volume_kernel_m3": fsum(m / r for r in rho),
                "volume_capped_m3": fsum(m / max(r, RHO) for r in rho),
                "volume_envelope_m3": envelope,
                "density_low": min(rho),
                "density_high": max(rho),
            }
        )
    delta = measures[-1]["stored_j"] - measures[0]["stored_j"]
    ranges = {
        k: [min(s[k] for s in measures), max(s[k] for s in measures)]
        for k in measures[0]
        if k != "t"
    }
    return {
        "reference_volume_m3": nominal,
        "sample_ranges": ranges,
        "stored_change_j": delta,
        "unattributed_j": delta
        + doc["stats"]["drag_loss_j"]
        + doc["stats"]["released_j"],
        "energy_closed": False,
        "note": "Includes untracked wall work, viscosity, unresolved lift, contact damping and integration error.",
        "samples": measures,
    }
