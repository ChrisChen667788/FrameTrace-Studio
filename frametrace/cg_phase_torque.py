"""Independent z-axis angular impulse audit of the isolated 577 wall operator."""

from collections import Counter
from dataclasses import replace
from math import fsum, hypot, isfinite

from . import cg_fluid as sph
from .cg_field import require
from .cg_fluid_audit import audit, config, restore
from .cg_phase import FRICTION, PhaseLiquid
from .cg_refine import digest
from .mill_3d import ZERO, _add, _dot


def axial(r, vector):
    return r[0] * vector[1] - r[1] * vector[0]


def observe(liquid, position, velocity):
    """Apply just the contact. The entering state is already advected."""
    require(
        all(len(v) == 3 and all(isfinite(x) for x in v) for v in (position, velocity)),
        "Invalid phase-space point",
    )
    m = liquid.mass
    omega = liquid.case.omega
    x, y, z = position
    r = hypot(x, y)
    radial = r > 1 - 0.5 * liquid.dx
    cap = abs(z) > 0.5 - 0.5 * liquid.dx
    region = (
        "rim" if radial and cap else "radial" if radial else "end" if cap else "free"
    )
    point, slide = sph.Liquid.bound(liquid, position, velocity)
    work0, loss0 = liquid.motor_work, liquid.slip_loss
    projected, after = liquid.bound(position, velocity)
    require(point == projected, "Inconsistent radial projection")
    # The prescribed circular liner rotates at R = 1 m, while the SPH centre
    # sits at R - h/2. At a pure endcap hit both lever arms have identical xy.
    wall = (x / r, y / r, z) if radial else point
    jt = _add(ZERO, _add(after, slide, -1), m)
    jn = _add(ZERO, _add(slide, velocity, -1), m)
    liner = axial(wall, jt)
    at_centre = axial(point, jt)
    normal = axial(point, jn)
    projection = m * axial(_add(point, position, -1), velocity)
    change = m * (axial(projected, after) - axial(position, velocity))
    mismatch = change - liner
    energy = 0.5 * m * (_dot(after, after) - _dot(velocity, velocity))
    impact = 0.5 * m * (_dot(velocity, velocity) - _dot(slide, slide))
    work = liquid.motor_work - work0
    loss = liquid.slip_loss - loss0
    angular_error = mismatch - (projection + normal + at_centre - liner)
    power_error = work - omega * liner
    energy_error = energy + impact + loss - work
    require(
        abs(angular_error) < 1e-9
        and abs(power_error) < 1e-9
        and abs(energy_error) < 1e-9
        and loss >= -1e-12
        and impact >= -1e-10,
        "Failed independent wall impulse identities",
    )
    return {
        "region": region,
        "wall_radius_m": hypot(*wall[:2]),
        "centre_radius_m": hypot(*point[:2]),
        "contact_angular_impulse_nms": liner,
        "wall_reaction_nms": -liner,
        "fluid_delta_l_nms": change,
        "normal_nms": normal,
        "projection_nms": projection,
        "arm_difference_nms": at_centre - liner,
        "unresolved_nms": mismatch,
        "work_j": work,
        "slip_j": loss,
        "impact_j": impact,
        "delta_ke_j": energy,
        "angular_error_nms": angular_error,
        "power_error_j": power_error,
        "energy_error_j": energy_error,
    }


def summarize(samples):
    terms = (
        "contact_angular_impulse_nms",
        "wall_reaction_nms",
        "fluid_delta_l_nms",
        "projection_nms",
        "normal_nms",
        "arm_difference_nms",
        "unresolved_nms",
        "work_j",
        "slip_j",
        "impact_j",
        "delta_ke_j",
    )
    return {
        "regions": dict(Counter(x["region"] for x in samples)),
        "sum": {k: fsum(x[k] for x in samples) for k in terms},
        "absolute_unresolved_nms": fsum(abs(x["unresolved_nms"]) for x in samples),
        "max_abs": {
            k: max((abs(x[k]) for x in samples), default=0.0)
            for k in ("angular_error_nms", "power_error_j", "energy_error_j")
        },
    }


def report(raw):
    """Reconstruct the first incoming state after each saved nonterminal sample.

    The three counterfactual wall speeds see exactly the same incoming data.
    These independent samples must not be integrated as a continuous history.
    """
    audit(raw)
    case = config(raw)
    require(case.omega > 0, "Expected positive reference rotation")
    modes = {
        key: PhaseLiquid(replace(case, omega=speed), FRICTION, 1)
        for key, speed in (
            ("forward", case.omega),
            ("stationary", 0),
            ("reverse", -case.omega),
        )
    }
    samples = {k: [] for k in modes}
    for frame in raw["frames"][:-1]:
        grains, _, liquid = restore(case, frame)
        for g in grains:
            liquid.couple(g)
        for i, (p, v, a) in enumerate(
            zip(liquid.p, liquid.v, liquid.forces(), strict=True)
        ):
            velocity = _add(v, a, liquid.dt)
            point = _add(p, velocity, liquid.dt)
            if (
                hypot(*point[:2]) <= 1 - 0.5 * liquid.dx
                and abs(point[2]) <= 0.5 - 0.5 * liquid.dx
            ):
                continue
            for name, wall in modes.items():
                samples[name].append(
                    {"t": frame["t"] + liquid.dt, "id": i}
                    | observe(wall, point, velocity)
                )
    return {
        "schema": "frametrace.cg.phase.torque.1",
        "source_digest": digest(raw),
        "axis": "simulation_z",
        "start_states": len(raw["frames"]) - 1,
        "dt_s": 1 / case.fluid_hz,
        "friction": FRICTION,
        "summaries": {
            key: {"omega_rad_s": modes[key].case.omega} | summarize(rows)
            for key, rows in samples.items()
        },
        "samples": samples,
        "continuous_history": False,
        "angular_closure_proven": False,
        "simulation_updates": [],
        "calibrated": False,
        "signed_off": False,
    }


def by_region(doc):
    """Produce standalone regional sums from already recomputed contact records."""
    result = {}
    for mode, rows in doc["samples"].items():
        result[mode] = {}
        for key in ("radial", "end", "rim"):
            selected = [r for r in rows if r["region"] == key]
            result[mode][key] = summarize(selected) | {
                "nonzero_torque": sum(
                    abs(r["contact_angular_impulse_nms"]) > 1e-12 for r in selected
                )
            }
    return result
