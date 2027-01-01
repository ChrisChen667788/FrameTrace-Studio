"""Offline comparative wet-mill coupling runs, never mutates the film cache."""

from itertools import pairwise
from math import fsum, log2

from .cg_coupling_stage_events import fracture, persistence, topology_delta
from .cg_coupling_stage_meter import meter_report
from .cg_coupling_stage_solver import Centered, Constrained, Dispersed, Reciprocal
from .cg_dynamics_next import convergence, limits, wall_budget
from .cg_dynamics_next_wet import SpinWater, trial
from .cg_field import require
from .cg_fluid_audit import audit, config, restore
from .cg_refine import digest

SCHEMA = "frametrace.cg.coupling-stage.1"
PLAN = {
    "baseline": (SpinWater, 480),
    "euler": (Reciprocal, 480),
    "centered": (Centered, 480),
    "reciprocal": (Constrained, 480),
    "mid": (Constrained, 960),
    "fine": (Constrained, 1920),
    "disperse": (Dispersed, 480),
}


def ledger(doc):
    w = doc["work"]
    exchange = (
        w["solid_exchange_j"]
        + w["exchange_j"]
        + doc["dissipated_drag_j"]
        - w["buoyancy_j"]
    )
    kick = (
        w["kick_j"]
        + w["shear_heat_j"]
        - w["gravity_j"]
        + w["compression_change_j"]
        + w["spring_change_j"]
    )
    direct = fsum(s["residual_j"] for s in doc["series"])
    require(abs(exchange) < 1e-6 and abs(kick - direct) < 1e-6, "Unattributed work")
    require(
        max(w["abs_exchange_nms"], w["abs_shear_nms"]) < 1e-6, "Internal reaction drift"
    )
    largest = max(doc["series"], key=lambda r: abs(r["residual_j"]))
    return {
        "transfer_error_j": exchange,
        "pressure_gravity_j": kick,
        "residual_j": kick + exchange,
        "worst_t_rel_s": largest["t_rel"],
        "worst_j": largest["residual_j"],
        "absolute_j": fsum(abs(s["residual_j"]) for s in doc["series"]),
        "whole_mill_closed": False,
    }


def study_time(runs, diag):
    keys = ("reciprocal", "mid", "fine")
    result = convergence([runs[k] for k in keys])
    residuals = [abs(diag[k]["energy"]["residual_j"]) for k in keys]
    shapes = [diag[k]["fracture"]["final"] for k in keys]
    result.update(
        energy_abs_j=residuals,
        energy_orders=[
            log2(x / y) if x and y else None for x, y in pairwise(residuals)
        ],
        same_fragments=shapes[0] == shapes[1] == shapes[2],
        isolated_below_h10=all(diag[k]["crowding"]["max_component"] == 0 for k in keys),
    )
    return result


def closure(source, raw, runs, start, count, meter=None):
    case = config(raw)
    require(source == digest(raw) and runs.keys() == PLAN.keys(), "Input provenance")
    grains, bonds, _ = restore(case, raw["frames"][start])
    diag = {}
    for name, (factory, hz) in PLAN.items():
        r = runs[name]
        require(
            r["source"] == source
            and r["controls"]["rate"] == hz
            and r["controls"]["start"] == start
            and r["controls"]["count"] == count
            and r["controls"]["dem_hz"] == case.dem_hz
            and len(r["samples"]) == count
            and r["controls"]["seed"] == case.seed
            and r["signed_off"] is r["calibrated"] is False
            and len(r["series"]) == count * hz // 24,
            "Swapped or partial trial",
        )
        d = {
            "limits": limits(r),
            "budget": wall_budget(r),
            "fracture": fracture(grains, bonds, r["events"], case, start, count),
        }
        if factory is not SpinWater:
            d["energy"] = ledger(r)
            d["crowding"] = persistence(r["series"], hz)
        diag[name] = d
    timing = study_time(runs, diag)
    differences = {
        k: topology_delta(diag["reciprocal"]["fracture"], diag[k]["fracture"])
        for k in ("fine", "disperse", "baseline")
    }
    ref = diag["baseline"]
    new = diag["reciprocal"]
    summary = {
        "baseline_internal_nms": ref["budget"]["internal_torque_defect_nms"],
        "coupled_internal_nms": new["budget"]["internal_torque_defect_nms"],
        "coupled_energy_residual_j": new["energy"]["residual_j"],
        "baseline_min_spacing_h": ref["limits"]["min_spacing_h"],
        "coupled_min_spacing_h": new["limits"]["min_spacing_h"],
        "dispersed_min_spacing_h": diag["disperse"]["limits"]["min_spacing_h"],
        "coupled_broken": len(runs["reciprocal"]["events"]),
        "time_rms_mm": [r["solid_rms_mm"] for r in timing["adjacent"]],
        "convergence_proven": False,
    }
    calibration = meter_report(
        meter,
        start / 24,
        (start + count) / 24,
        case.omega,
        new["budget"]["mechanical_input_j"],
    )
    return {
        "schema": SCHEMA,
        "source": source,
        "runs": runs,
        "diagnostics": diag,
        "summary": summary,
        "time": timing,
        "topology_delta": differences,
        "calibration": calibration,
        "calibrated": False,
        "signed_off": False,
        "simulation_updates": [],
    }


def review(raw, start=4, count=4, meter=None):
    case = config(raw)
    require(
        type(start) is int
        and type(count) is int
        and start >= 0
        and 1 <= count <= 12
        and start + count < case.frames,
        "Restart bounds",
    )
    require(
        case.fluid_hz == 480 and case.dem_hz == 15360 and case.buoyancy,
        "Clock or physics mismatch",
    )
    audit(raw)
    if meter is not None:
        meter_report(meter, start / 24, (start + count) / 24, case.omega, 0.0)
    source = digest(raw)
    runs = {
        name: trial(raw, start, count, hz, water_factory=factory)
        for name, (factory, hz) in PLAN.items()
    }
    return closure(source, raw, runs, start, count, meter)
