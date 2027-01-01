"""Independent assessment of the wet-mill research window (801–850)."""

from itertools import pairwise
from math import dist, fsum, log2, sqrt
from statistics import fmean

from . import cg_fluid as sph
from .cg_dynamics_next_motion import Ball, forecast
from .cg_dynamics_next_volume import profile
from .cg_dynamics_next_wet import trial
from .cg_field import require
from .cg_fluid_audit import audit, config, restore
from .cg_phase import FRICTION
from .cg_phase_surface import DEFAULT_RADIUS
from .cg_refine import digest

RUNS = {
    "base": (480, FRICTION, 1),
    "mid": (960, FRICTION, 1),
    "fine": (1920, FRICTION, 1),
    "smooth": (480, 0.0, 1),
    "volume": (480, FRICTION, 2),
}


def closest_spacing(rows):
    """Connected warning intervals, never a claim of real droplets."""
    alerts = []
    for row in rows:
        if row["min_spacing_h"] < 0.1:
            if not alerts or alerts[-1]["closed"]:
                alerts.append(
                    {
                        "first_s": row["t_rel"],
                        "min_h": row["min_spacing_h"],
                        "closed": False,
                    }
                )
            alerts[-1]["last_s"] = row["t_rel"]
            alerts[-1]["min_h"] = min(alerts[-1]["min_h"], row["min_spacing_h"])
        elif alerts:
            alerts[-1]["closed"] = True
    return alerts


def limits(doc):
    samples = doc["samples"]
    require(
        doc["peak_cfl"] < sph.CFL_LIMIT and doc["peak_ratio"] <= sph.COMPRESSION_LIMIT,
        "Stability limit",
    )
    return {
        "cfl_margin": sph.CFL_LIMIT - doc["peak_cfl"],
        "density_margin": sph.COMPRESSION_LIMIT - doc["peak_ratio"],
        "min_spacing_h": min(r["min_spacing_h"] for r in doc["series"]),
        "proximity_intervals": closest_spacing(doc["series"]),
        "max_readback": {
            k: max(abs(s[k]) for s in samples)
            for k in ("energy_error_j", "momentum_error_ns", "angular_error_nms")
        },
    }


def wall_budget(doc):
    w = doc["work"]
    slip = w["slip_j"]
    normal = w["normal_j"]
    require(slip >= 0 and normal >= 0, "Negative loss")
    return {
        "normal_loss_j": normal,
        "slip_loss_j": slip,
        "mechanical_input_j": w["wall_j"],
        "wall_net_j": w["wall_j"] - slip - normal,
        "spin_ke_j": doc["samples"][-1]["spin_energy_j"],
        "coupling_work_j": w["solid_exchange_j"] + w["exchange_j"],
        "coupling_after_drag_j": w["solid_exchange_j"]
        + w["exchange_j"]
        + doc["dissipated_drag_j"],
        "internal_torque_defect_nms": w["viscous_torque_nms"]
        + w["exchange_defect_nms"],
        "physical_energy_closed": False,
        "physical_torque_closed": False,
    }


def compare(left, right, axis):
    a, b = left["controls"], right["controls"]
    require(
        axis in ("rate", "mu", "shells")
        and left["source"] == right["source"]
        and {k for k in a if a[k] != b[k]} == {axis}
        and a.keys() == b.keys(),
        "Confounded comparison",
    )
    solid = []
    roof = []
    for arow, brow in zip(left["samples"], right["samples"], strict=True):
        require(arow["t"] == brow["t"], "Sample phase drift")
        solid.extend(
            dist(x, y) ** 2 for x, y in zip(arow["xyz"], brow["xyz"], strict=True)
        )
        roof.extend(
            (x - y) ** 2 for x, y in zip(arow["surface"], brow["surface"], strict=True)
        )
    ae, be = ({tuple(e["pair"]): e["t"] for e in d["events"]} for d in (left, right))
    common = ae.keys() & be.keys()
    return {
        "axis": axis,
        "from": a[axis],
        "to": b[axis],
        "solid_rms_mm": 1000 * sqrt(fmean(solid)),
        "max_solid_mm": 1000 * sqrt(max(solid)),
        "envelope_rms_mm": 1000 * sqrt(fmean(roof)),
        "bond_symdiff": [list(pair) for pair in sorted(ae.keys() ^ be.keys())],
        "largest_common_break_shift_ms": max(
            (1000 * abs(ae[k] - be[k]) for k in common), default=None
        ),
        "wall_work_delta_j": right["work"]["wall_j"] - left["work"]["wall_j"],
        "lift_delta_ns": right["lift_ns"] - left["lift_ns"],
    }


def slope(x, y):
    if not x or not y:
        return None
    return log2(x / y)


def convergence(series):
    require(len(series) == 3, "Need three temporal resolutions")
    low, mid, high = [s["controls"]["rate"] for s in series]
    require(high == 2 * mid == 4 * low, "Non-doubling frequency")
    d1, d2 = [compare(x, y, "rate") for x, y in pairwise(series)]
    keys = ("solid_rms_mm", "max_solid_mm", "envelope_rms_mm")
    ratios = {k: slope(d1[k], d2[k]) for k in keys}
    stable = not d1["bond_symdiff"] and not d2["bond_symdiff"]
    return {
        "adjacent": [d1, d2],
        "log2_ratio": ratios,
        "same_bond_set": stable,
        "shrinking_all": all(v is not None and v > 0 for v in ratios.values()),
        "convergence_proven": False,
    }


def dispersion(rows):
    total = fsum(row["volume_m3"] for row in rows)
    no_return = [
        row["id"] for row in rows if row["centroid"] and row["exchange"] is None
    ]
    return {
        "displaced_m3": total,
        "roof_bias_m3": fsum(r["hidden_air_m3"] for r in rows),
        "wet_bodies": sum(bool(r["centroid"]) for r in rows),
        "no_reaction_stencil": no_return,
        "virtual_reactions": sum(bool(r["exchange"]) for r in rows),
        "max_angular_error_nms": max(
            (r["exchange"]["torque_error_nms"] for r in rows if r["exchange"]),
            default=None,
        ),
    }


def geometry_at(raw, index):
    case = config(raw)
    grains, bonds, liquid = restore(case, raw["frames"][index])
    balls = [Ball(g.p, g.v, g.r, g.mass) for g in grains]
    views = {}
    for n, radius in (
        (8, DEFAULT_RADIUS),
        (16, DEFAULT_RADIUS),
        (32, DEFAULT_RADIUS),
        (16, 1.0),
    ):
        rows = profile(liquid, grains, n, radius)
        name = "wide" if radius == 1.0 else str(n)
        views[name] = {"summary": dispersion(rows), "grains": rows}
    diffs = [
        fsum(
            abs(a["volume_m3"] - b["volume_m3"])
            for a, b in zip(views[l]["grains"], views[r]["grains"], strict=True)
        )
        for l, r in (("8", "16"), ("16", "32"), ("16", "wide"))
    ]
    return {
        "sample": index,
        "t": raw["frames"][index]["t"],
        "probes": views,
        "l1_volume_difference_m3": {
            "8_to_16": diffs[0],
            "16_to_32": diffs[1],
            "support_change": diffs[2],
        },
        "swept_pairs": forecast(balls, 1 / sph.FPS, bonds),
        "initial_spin_assumption": "zero",
    }


def review(raw, start=4, count=4):
    base = audit(raw)
    case = config(raw)
    require(
        type(start) is int
        and type(count) is int
        and 0 <= start
        and 1 <= count <= 12
        and start + count < case.frames,
        "Choose a 1–12 frame restart window",
    )
    require(
        case.dem_hz == 15360 and case.buoyancy and case.fluid_hz == 480,
        "Use the original coupled source",
    )
    studies = {
        k: trial(raw, start, count, hz, mu, n) for k, (hz, mu, n) in RUNS.items()
    }
    return {
        "schema": "frametrace.cg.dynamics-window.1",
        "source": digest(raw),
        "baseline": base,
        "runs": studies,
        "diagnostics": {
            k: {"limits": limits(v), "budget": wall_budget(v)}
            for k, v in studies.items()
        },
        "time": convergence([studies[k] for k in ("base", "mid", "fine")]),
        "friction": compare(studies["base"], studies["smooth"], "mu"),
        "immersion": compare(studies["base"], studies["volume"], "shells"),
        "snapshots": [geometry_at(raw, i) for i in (start, start + count)],
        "signed_off": False,
        "calibrated": False,
        "simulation_updates": [],
    }
