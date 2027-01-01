"""Matched-charge mill refinements. All units SI. No fitted industrial coefficients."""

import hashlib
import itertools
import json
import math
from dataclasses import asdict
from math import dist, fsum, hypot, log
from statistics import fmean

from .cg_fluid import FPS, RHO, SOUND, VISC, Case, G, Liquid, grid, solid_step, surface
from .mill_3d import STIFFNESS, ZERO, _add, _charge, _contact, _dot, _sum
from .mill_surface import _fragments

MASS = 562.5
SCHEMA = "frametrace.cg.refine.1"
BASE = Case(dem_hz=15360, fluid_hz=960, wall_factor=6, contact_factor=6)


class FineTimeCase(Case):
    """Extra SPH resolution confined to the matched-charge study."""

    _rates = (1920,)

    def __post_init__(self):
        super().__post_init__()
        if asdict(self) != (asdict(BASE) | {"fluid_hz": 1920, "frames": self.frames}):
            raise ValueError("1920 Hz only supported on the fixed temporal study")


def digest(data):
    raw = json.dumps(
        data, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def kinetic(vectors, m):
    return 0.5 * m * math.fsum(_dot(v, v) for v in vectors)


class MeteredLiquid(Liquid):
    """Trim the upper row in reflection orbits, then normalize mass exactly."""

    def __init__(self, case):
        if case.across not in (8, 10, 12) or case.level != BASE.level:
            raise ValueError(
                "Only the 8, 10, 12 study and reference fill are supported"
            )
        super().__init__(case)
        self.original_mass = self.mass * len(self.p)
        self.initial_count = len(self.p)
        by_orbit = {}
        for i, (x, y, z) in enumerate(self.p):
            orbit = (round(y, 10), round(abs(x), 10), round(abs(z), 10))
            by_orbit.setdefault(orbit, []).append(i)
        if any(len(group) != 4 for group in by_orbit.values()):
            raise ValueError("Non-symmetric starting liquid")
        # Round exact half-orbits upward, independent of floating 1/12 rounding.
        target = math.floor(MASS * case.across**3 / (4 * RHO) + 0.5)
        # Exclude evenly spaced orbits on the top layer. Keep every submerged cell.
        level = max(o[0] for o in by_orbit)
        top = sorted(o for o in by_orbit if o[0] == level)
        cut = len(by_orbit) - target
        if not 0 <= cut < len(top):
            raise ValueError("Insufficient upper cells")
        skip = {
            i
            for j in range(cut)
            for i in by_orbit[top[int((j + 0.5) * len(top) / cut)]]
        }
        self.p = [p for i, p in enumerate(self.p) if i not in skip]
        self.mass = MASS / len(self.p)
        self.v = [ZERO] * len(self.p)
        self.peak_ratio = 0.0
        self.rebuild()
        self.viscosity = self.fluid_wall_loss = 0.0

    def forces(self):
        # Left-rule work of the equal-and-opposite velocity interaction.
        m, rho = self.mass, self.rho
        self.viscosity += (
            4
            * VISC
            * m
            * m
            * self.dt
            * math.fsum(
                w
                * d
                * math.dist(self.v[j], self.v[i]) ** 2
                / ((rho[i] + rho[j]) * (d * d + 0.01 * self.dx**2))
                for i, j, d, w in self.pairs
            )
        )
        return super().forces()

    def bound(self, pos, v):
        q, w = super().bound(pos, v)
        self.fluid_wall_loss += 0.5 * self.mass * (_dot(v, v) - _dot(w, w))
        return q, w


def wall_and_contact(grains, bonds, case, meter=None):
    """Audit work at the velocities used by the legacy solid integrator."""
    dt = 1 / case.dem_hz
    velocities = [_add(g.v, (0.0, -G * RHO / g.rho * dt, 0.0)) for g in grains]
    drive = damping = slip = bond_damping = 0.0

    if meter is not None:
        meter.begin(grains, velocities)

    def contact(normal, penetration, rel, mass, factor, j=None):
        nonlocal damping, slip
        force = _contact(normal, penetration * factor, rel, mass * factor)
        if meter is not None:
            meter.record(i, j, normal, STIFFNESS * factor * penetration, force)
        normal_force = _dot(force, normal)
        speed = _dot(rel, normal)
        damping += (STIFFNESS * factor * penetration - normal_force) * speed
        slip += normal_force * speed - _dot(force, rel)
        return force

    # After fracture most rows have no live links. Avoid a tuple allocation
    # and failed dictionary lookup for every pair in those rows. Preserve
    # the original pair order and do not cull stretched, still-live bonds.
    linked = {i for i, _ in bonds}
    for i, g in enumerate(grains):
        has_bonds = i in linked
        x, y, z = g.p
        r = math.sqrt(x * x + y * y)
        liner = (-case.omega * y, case.omega * x, 0.0)
        relative = _add(velocities[i], liner, -1)
        if r + g.r > 1:
            drive += _dot(
                liner,
                contact(
                    (-x / r, -y / r, 0.0),
                    r + g.r - 1,
                    relative,
                    g.mass,
                    case.wall_factor,
                ),
            )
        if abs(z) + g.r > 0.5:
            drive += _dot(
                liner,
                contact(
                    (0, 0, -1 if z > 0 else 1), abs(z) + g.r - 0.5, relative, g.mass, 1
                ),
            )
        for j in range(i + 1, len(grains)):
            h = grains[j]
            rest = bonds.get((i, j)) if has_bonds else None
            if rest is None and abs(x - h.p[0]) > g.r + h.r:
                continue
            d = math.dist(g.p, h.p)
            if rest is None and d >= g.r + h.r:
                continue
            if rest and d > rest * (1 + case.strain):
                continue
            if d < 1e-10:
                raise ArithmeticError("Degenerate contact")
            n = tuple((a - b) / d for a, b in zip(g.p, h.p, strict=True))
            rel = _add(velocities[i], velocities[j], -1)
            m = g.mass * h.mass / (g.mass + h.mass)
            if rest is None:
                contact(n, g.r + h.r - d, rel, m, case.contact_factor, j)
            else:
                if meter is not None:
                    elastic = STIFFNESS * (rest - d)
                    total = elastic - 0.1 * math.sqrt(STIFFNESS * m) * _dot(n, rel)
                    meter.record(i, j, n, elastic, _add(ZERO, n, total))
                bond_damping += 0.1 * math.sqrt(STIFFNESS * m) * _dot(n, rel) ** 2
    return tuple(dt * v for v in (drive, damping, slip, bond_damping))


def _storage(case, rows, m):
    """Match the original energy audit, allowing independent SPH mass and spacing."""
    bed = grid()[2]
    measures = []
    for row in rows:
        fluid = row["fluid"]
        solid = row["particles"]
        rho = [f[6] for f in fluid]
        envelope = (
            fsum(y - b for strip in row["y"] for y, b in zip(strip, bed, strict=True))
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
    return measures, delta


def study(case, *, meter=None):
    """Advance one deterministic case and save surface and body probes, not the particle cloud."""
    liq = MeteredLiquid(case) if meter is None else meter.make_liquid(case)
    return _integrate(case, liq, meter)


def _integrate(case, liq, meter=None):
    grains, bonds = _charge(case.seed)

    def momentum():
        return _add(liq.momentum(), _sum(_add(ZERO, g.v, g.mass) for g in grains))

    def speed_energy():
        return kinetic(liq.v, liq.mass) + 0.5 * math.fsum(
            g.mass * _dot(g.v, g.v) for g in grains
        )

    initial = momentum()
    rows = []
    events = []
    tick = 0
    ext = ZERO
    penetration = residual = drive = normal = sliding = damping = exchange = 0.0
    for frame in range(case.frames):
        if frame:
            for _ in range(case.fluid_hz // FPS):
                before = speed_energy()
                for g in grains:
                    liq.couple(g)
                exchange += speed_energy() - before
                liq.advance()
                ext = _add(ext, (0.0, -G * MASS * liq.dt, 0.0))
                for _ in range(case.dem_hz // case.fluid_hz):
                    work, radial, tangent, bond = wall_and_contact(
                        grains, bonds, case, meter
                    )
                    drive += work
                    normal += radial
                    sliding += tangent
                    damping += bond
                    impulse, overlap = solid_step(grains, bonds, case, tick, events)
                    if meter is not None:
                        meter.end(grains)
                    penetration = max(penetration, overlap)
                    ext = _add(ext, impulse)
                    tick += 1
        residual = max(
            residual, math.dist(momentum(), _add(initial, _add(ext, liq.wall)))
        )
        if residual > 1e-6 or len(bonds) + len(events) != 72:
            raise ArithmeticError("Momentum or topology balance failed")
        row = {
            "t": frame / FPS,
            "particles": [g.row(i) for i, g in enumerate(grains)],
            "bonds": [list(b) for b in bonds],
            "fluid": liq.state(),
            "y": surface(liq),
        }
        rows.append(row)
        if meter is not None:
            meter.observe(
                liq,
                math.fsum(e["released_j"] for e in events),
                normal + sliding + damping,
                drive,
                exchange,
            )
    components = _fragments(rows[-1])
    released = math.fsum(e["released_j"] for e in events)
    measures, change = _storage(case, rows, liq.mass)
    # Separate signed buoyant work from dissipative drag, including the cross term.
    lift_work = exchange + liq.dissipated
    losses = {
        "drag": liq.dissipated,
        "rupture": released,
        "viscosity": liq.viscosity,
        "fluid_wall": liq.fluid_wall_loss,
        "solid_normal": normal,
        "sliding": sliding,
        "bond_damping": damping,
    }
    remainder = change + math.fsum(losses.values()) - drive - lift_work
    return {
        "schema": SCHEMA,
        "case": asdict(case),
        "n": len(liq.p),
        "initial_n": liq.initial_count,
        "unmatched_mass_kg": liq.original_mass,
        "mass_kg": liq.mass * len(liq.p),
        "mass_factor": liq.mass / (RHO * liq.dx**3),
        "body_mass_kg": math.fsum(g.mass for g in grains),
        "peak_cfl": liq.peak_cfl,
        "peak_overlap_m": penetration,
        "peak_density_ratio": liq.peak_ratio,
        "impulse_error_ns": residual,
        "events": events,
        "fragments": len(components),
        "broken": len(events),
        "energy": {
            "storage_delta_j": change,
            "losses_j": losses,
            "liner_work_j": drive,
            "lift_work_j": lift_work,
            "unattributed_before_j": change + liq.dissipated + released,
            "unattributed_j": remainder,
            "closed": False,
        },
        "observations": measures,
        "samples": [
            {
                "t": r["t"],
                "xyz": [[p[k] for k in "xyz"] for p in r["particles"]],
                "surface": [y for line in r["y"] for y in line],
            }
            for r in rows
        ],
        "calibrated": False,
        "signed_off": False,
    }


def verify(doc):
    """Fail closed on simple cache mix-ups. Consumers should pin the full file hash too."""
    factory = FineTimeCase if doc["case"]["fluid_hz"] == 1920 else Case
    case = factory(**doc["case"])
    if (
        doc["schema"] != SCHEMA
        or doc["calibrated"] is not False
        or doc["signed_off"] is not False
    ):
        raise ValueError("Wrong result scope")
    init = MeteredLiquid(case)
    if (
        doc["n"] != len(init.p)
        or not math.isclose(doc["mass_kg"], MASS, abs_tol=1e-9)
        or doc["unmatched_mass_kg"] != init.original_mass
        or doc["initial_n"] != init.initial_count
        or doc["mass_factor"] != init.mass / (RHO * init.dx**3)
    ):
        raise ValueError("Different liquid mass or spacing")
    grains, bonds = _charge(case.seed)
    if doc["body_mass_kg"] != math.fsum(g.mass for g in grains):
        raise ValueError("Solid inventory changed")
    last = -1
    for e in doc["events"]:
        pair = tuple(e["pair"])
        if (
            not last <= e["t"] < (case.frames - 1) / FPS
            or e["t"] < 0
            or pair not in bonds
            or round(e["t"] * case.dem_hz) / case.dem_hz != e["t"]
            or not case.strain < e["elongation"] < 1
            or not math.isclose(
                e["released_j"],
                0.5 * STIFFNESS * (bonds[pair] * e["elongation"]) ** 2,
                rel_tol=1e-10,
            )
        ):
            raise ValueError("Event or fracture energy mismatch")
        last = e["t"]
        del bonds[pair]
    final = _fragments(
        {"bonds": list(bonds), "particles": [g.row(i) for i, g in enumerate(grains)]}
    )
    if doc["broken"] != len(doc["events"]) or len(final) != doc["fragments"]:
        raise ValueError("Topology mismatch")
    if (
        len(doc["samples"]) != case.frames
        or len(doc["observations"]) != case.frames
        or doc["samples"][0]["xyz"] != [list(g.p) for g in grains]
    ):
        raise ValueError("Timing or initial layout changed")
    if doc["samples"][0]["surface"] != [v for strip in surface(init) for v in strip]:
        raise ValueError("Initial surface mismatch")
    bed = grid()[2] * 24
    for i, (r, o) in enumerate(zip(doc["samples"], doc["observations"], strict=True)):
        if (
            r["t"] != i / FPS
            or r["t"] != o["t"]
            or len(r["xyz"]) != len(grains)
            or len(r["surface"]) != 48 * 24
        ):
            raise ValueError("Incomplete sampling")
        for g, p in zip(grains, r["xyz"], strict=True):
            if (
                len(p) != 3
                or not math.hypot(*p[:2]) + g.r <= 1.025
                or not abs(p[2]) + g.r <= 0.525
            ):
                raise ValueError("Invalid body position")
        if not all(b <= v <= -b for b, v in zip(bed, r["surface"], strict=True)):
            raise ValueError("Invalid free boundary")
        if not (
            0 < o["density_low"] <= o["density_high"] <= 1.55 * RHO
            and all(
                o[k] >= 0
                for k in (
                    "kinetic_j",
                    "potential_j",
                    "compression_j",
                    "spring_j",
                    "volume_envelope_m3",
                    "volume_kernel_m3",
                    "volume_capped_m3",
                )
            )
        ):
            raise ValueError("Invalid mass or storage")
        if not math.isclose(
            o["stored_j"],
            math.fsum(
                o[q] for q in ("kinetic_j", "potential_j", "compression_j", "spring_j")
            ),
            abs_tol=1e-8,
        ):
            raise ValueError("Storage readback error")
    energy = doc["energy"]
    losses = energy["losses_j"]
    total = math.fsum(losses.values())
    delta = doc["observations"][-1]["stored_j"] - doc["observations"][0]["stored_j"]
    if (
        energy["closed"] is not False
        or set(losses)
        != {
            "drag",
            "rupture",
            "viscosity",
            "fluid_wall",
            "solid_normal",
            "sliding",
            "bond_damping",
        }
        or any(x < -1e-9 for x in losses.values())
        or not math.isclose(
            losses["rupture"], math.fsum(e["released_j"] for e in doc["events"])
        )
        or delta != energy["storage_delta_j"]
        or not math.isclose(
            delta + losses["drag"] + losses["rupture"],
            energy["unattributed_before_j"],
            abs_tol=1e-7,
        )
        or not math.isclose(
            energy["unattributed_j"],
            delta + total - energy["liner_work_j"] - energy["lift_work_j"],
            abs_tol=1e-7,
        )
    ):
        raise ValueError("Energy bookkeeping differs")
    if not (
        0 <= doc["impulse_error_ns"] <= 1e-6
        and 0 < doc["peak_cfl"] < 0.37
        and 0 <= doc["peak_overlap_m"] <= 0.025
        and 0 < doc["peak_density_ratio"] <= 1.55
    ):
        raise ValueError("Stability limit violated")
    digest(doc)
    return case


def match_source(legacy, baseline):
    from .cg_fluid_audit import audit, config

    case = verify(baseline)
    if case != config(legacy):
        raise ValueError("Different reference case")
    audit(legacy)
    if (
        baseline["events"] != legacy["events"]
        or baseline["mass_kg"] != legacy["stats"]["liquid_mass_kg"]
    ):
        raise ValueError("Reference events differ")
    for row, r in zip(legacy["frames"], baseline["samples"], strict=True):
        if [y for line in row["y"] for y in line] != r["surface"] or [
            [g[k] for k in "xyz"] for g in row["particles"]
        ] != r["xyz"]:
            raise ValueError("Reference trajectory or surface differs")
    return {
        "frames_matched": case.frames,
        "particles_matched": len(r["xyz"]),
        "events_matched": len(baseline["events"]),
        "reference_signature": digest(legacy),
    }


def deltas(left, right):
    squares = []
    surfaces = []
    by_time = []
    peak = 0
    for a, b in zip(left["samples"], right["samples"], strict=True):
        if a["t"] != b["t"]:
            raise ValueError("Record time mismatch")
        xyz = [math.dist(x, y) for x, y in zip(a["xyz"], b["xyz"], strict=True)]
        ds = [(x - y) ** 2 for x, y in zip(a["surface"], b["surface"], strict=True)]
        squares.extend(s * s for s in xyz)
        surfaces.extend(ds)
        peak = max(peak, max(xyz))
        by_time.append(
            [a["t"], math.sqrt(fmean(s * s for s in xyz)), math.sqrt(fmean(ds))]
        )
    aa = {tuple(e["pair"]): e["t"] for e in left["events"]}
    bb = {tuple(e["pair"]): e["t"] for e in right["events"]}
    same = aa.keys() & bb.keys()
    return {
        "xyz_rms_mm": 1000 * math.sqrt(fmean(squares)),
        "surface_rms_mm": 1000 * math.sqrt(fmean(surfaces)),
        "max_xyz_mm": 1000 * peak,
        "by_time_s_m_m": by_time,
        "different_pairs": len(aa.keys() ^ bb.keys()),
        "common_pairs": len(same),
        "mean_break_time_drift_ms": 1000
        * fmean(abs(aa[k] - bb[k]) for k in sorted(same))
        if same
        else None,
        "loss_change_j": math.fsum(right["energy"]["losses_j"].values())
        - math.fsum(left["energy"]["losses_j"].values()),
    }


def compare_series(series, axis):
    """Ordered single-variable trials. Report differences, never award convergence automatically."""
    if axis not in ("across", "fluid_hz", "dem_hz") or len(series) != 3:
        raise ValueError("Require a three-level single-axis contrast")
    configs = [verify(d) for d in series]
    if any(
        (asdict(c) | {axis: getattr(configs[0], axis)}) != asdict(configs[0])
        for c in configs
    ):
        raise ValueError("Confounded contrast")
    levels = [getattr(c, axis) for c in configs]
    if sorted(set(levels)) != levels:
        raise ValueError("Levels out of order")
    d1, d2 = (deltas(a, b) for a, b in itertools.pairwise(series))
    ratios = {
        k: d2[k] / d1[k] if d1[k] else None
        for k in ("xyz_rms_mm", "surface_rms_mm", "max_xyz_mm")
    }
    return {
        "axis": axis,
        "levels": levels,
        "delta": [d1, d2],
        "ratios": ratios,
        "strictly_decreasing": all(v is not None and v < 1 for v in ratios.values()),
        "topology_stable": d1["different_pairs"] == d2["different_pairs"] == 0,
        "mass_range_kg": [
            min(d["mass_kg"] for d in series),
            max(d["mass_kg"] for d in series),
        ],
        "input_signatures": [digest(d) for d in series],
        "convergence_proven": False,
    }
