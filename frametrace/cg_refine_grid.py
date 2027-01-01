"""Resolution diagnostics on a pinned equal-charge experiment, in SI units.

Neither an energy identity nor smaller adjacent differences establish physical
convergence. Keep the raw errors, and test for time cancellation, initial
sampling bias, and changes in the connectivity of the solids.
"""

from itertools import groupby, pairwise
from math import fsum, isclose, log2, sqrt
from statistics import fmean

from . import cg_refine as model
from .cg_field import require
from .cg_refine_energy import WorkMeter
from .mill_3d import _charge
from .mill_surface import _fragments

TERMS = (
    "spring",
    "solid_kick",
    "contact_rule",
    "pressure",
    "wall_projection",
    "fluid_kick",
    "viscous_rule",
)
LEVELS = (480, 960, 1920)


def refine_time():
    """Generate the highest frequency without changing production defaults."""
    meter = WorkMeter()
    case = model.FineTimeCase(**(vars(model.BASE) | {"fluid_hz": LEVELS[-1]}))
    doc = model.study(case, meter=meter)
    model.verify(doc)
    return doc, meter.report(doc)


def _equal(a, b):
    return isclose(a, b, rel_tol=0, abs_tol=1e-7)


def balance(doc, audit):
    """Residual budget including cancellation hidden by an endpoint-only check."""
    signature = model.digest(audit)
    rows = audit["samples"]
    require(
        audit["schema"] == "frametrace.cg.refine.work.1"
        and audit["case"] == doc["case"]
        and audit["case_digest"] == model.digest(doc)
        and all(audit[k] is False for k in ("closed", "calibrated", "signed_off")),
        "Unrelated or signed work observer",
    )
    for row, obs in zip(rows, doc["observations"], strict=True):
        parts = row["cumulative_j"]
        require(
            row["t"] == obs["t"]
            and set(parts) == set(TERMS)
            and all(
                type(x) in (float, int)
                for x in (*parts.values(), row["original_j"], row["identity_error_j"])
            ),
            "Work channels or sample clock differ",
        )
        require(
            row["original_j"] - fsum(parts.values()) == row["identity_error_j"]
            and abs(row["identity_error_j"]) <= 1e-6
            and _equal(row["viscosity_midpoint_change_j"], -0.5 * parts["viscous_rule"])
            and _equal(
                row["midpoint_estimate_j"],
                row["original_j"]
                + row["contact_midpoint_change_j"]
                + row["viscosity_midpoint_change_j"],
            ),
            "Inconsistent discrete work",
        )
    require(
        rows[0]["original_j"] == 0
        and not any(rows[0]["cumulative_j"].values())
        and _equal(rows[-1]["original_j"], doc["energy"]["unattributed_j"])
        and max(abs(r["identity_error_j"]) for r in rows)
        == audit["max_abs_identity_error_j"],
        "Energy endpoint or identity mismatch",
    )
    windows = []
    for a, b in pairwise(rows):
        delta = {k: b["cumulative_j"][k] - a["cumulative_j"][k] for k in TERMS}
        windows.append(
            {
                "from_s": a["t"],
                "to_s": b["t"],
                "delta_j": delta,
                "residual_change_j": b["original_j"] - a["original_j"],
                "largest_term": max(TERMS, key=lambda k: abs(delta[k])),
            }
        )
    variation = fsum(abs(w["residual_change_j"]) for w in windows)
    return {
        "audit_digest": signature,
        "fluid_hz": doc["case"]["fluid_hz"],
        "final_j": rows[-1]["original_j"],
        "absolute_variation_j": variation,
        "peak_abs_residual_j": max(abs(r["original_j"]) for r in rows),
        "peak_interval": max(windows, key=lambda w: abs(w["residual_change_j"])),
        "terminal_components_j": rows[-1]["cumulative_j"],
        "closed": False,
    }


def _direction(a, b, uniform):
    aa, bb = (fsum(x * x for x in col) for col in (a, b))
    cosine = (
        fsum(x * y for x, y in zip(a, b, strict=True)) / sqrt(aa * bb)
        if aa and bb
        else None
    )
    return {
        "cosine": cosine,
        "log2_norm_ratio": 0.5 * log2(aa / bb) if aa and bb and uniform else None,
    }


def fracture(doc):
    """Trace connectivity losses in an already verified study.

    A link failure need not split a particle aggregate. Co-timed failures are
    processed as a group, so no artificial sequence or per-link energy attribution
    is imposed. We only use the graph and fixed masses, not initial radii of gyration.
    """
    grains, active = _charge(doc["case"]["seed"])
    nodes = [g.row(i) for i, g in enumerate(grains)]

    def components():
        return [p["ids"] for p in _fragments({"bonds": active, "particles": nodes})]

    pieces = components()
    initial = len(pieces)
    ore_mass = fsum(g.mass for g in grains if g.cluster >= 0)
    history = []
    for t, batch in groupby(doc["events"], key=lambda e: e["t"]):
        rows = list(batch)
        for row in rows:
            del active[tuple(row["pair"])]
        after = components()
        children = [ids for ids in after if ids not in pieces]
        history.append(
            {
                "t": t,
                "pairs": sorted(tuple(r["pair"]) for r in rows),
                "released_j": fsum(r["released_j"] for r in rows),
                "fragments_added": len(after) - len(pieces),
                "children": children,
                "split_parent_kg": fsum(
                    grains[i].mass for ids in children for i in ids
                ),
            }
        )
        pieces = after
    require(
        len(pieces) == doc["fragments"]
        and _equal(
            fsum(r["released_j"] for r in history), doc["energy"]["losses_j"]["rupture"]
        )
        and _equal(fsum(grains[i].mass for ids in pieces for i in ids), ore_mass),
        "Fragment mass, count or rupture work mismatch",
    )
    return {
        "initial": initial,
        "final": len(pieces),
        "ore_mass_kg": ore_mass,
        "history": history,
        "non_split_batches": sum(r["fragments_added"] == 0 for r in history),
        "split_batches": sum(r["fragments_added"] > 0 for r in history),
        "singleton_mass_fraction": fsum(
            grains[c[0]].mass for c in pieces if len(c) == 1
        )
        / ore_mass,
        "split_batch_work_j": fsum(
            r["released_j"] for r in history if r["fragments_added"] > 0
        ),
        "non_split_batch_work_j": fsum(
            r["released_j"] for r in history if not r["fragments_added"]
        ),
    }


def diagnose(series, axis):
    """Track trajectory direction, and envelope motion relative to each initial state."""
    contrast = model.compare_series(series, axis)
    initial = []
    vectors = []
    for a, b in pairwise(series):
        gap = [
            x - y
            for x, y in zip(
                a["samples"][0]["surface"], b["samples"][0]["surface"], strict=True
            )
        ]
        initial.append(1000 * sqrt(fmean(x * x for x in gap)))
        xyz, motion = [], []
        for p, q in zip(a["samples"], b["samples"], strict=True):
            xyz.extend(
                x - y
                for u, v in zip(p["xyz"], q["xyz"], strict=True)
                for x, y in zip(u, v, strict=True)
            )
            motion.extend(
                x - y - base
                for x, y, base in zip(p["surface"], q["surface"], gap, strict=True)
            )
        vectors.append((xyz, motion))
    uniform = contrast["levels"] == list(LEVELS) and axis == "fluid_hz"
    return contrast | {
        "initial_surface_rms_mm": initial,
        "surface_change_rms_mm": [
            1000 * sqrt(fmean(v * v for v in motion)) for _, motion in vectors
        ],
        "xyz_direction": _direction(vectors[0][0], vectors[1][0], uniform),
        "surface_change_direction": _direction(vectors[0][1], vectors[1][1], uniform),
        "order_verified": False,
    }


def report(history, temporal, spatial, audits, supports=None):
    """Use the two common levels pinned by the earlier 5-run comparison."""
    require(
        history["schema"] == "frametrace.cg.refinement-report.1"
        and history["short_window"] is False
        and history["signed_off"] is history["calibrated"] is False,
        "Require full unsigned study",
    )
    time, space = diagnose(temporal, "fluid_hz"), diagnose(spatial, "across")
    require(
        time["levels"] == list(LEVELS)
        and space["levels"] == [8, 10, 12]
        and temporal[1]["case"] == vars(model.BASE)
        and time["input_signatures"][:2] == history["temporal"]["input_signatures"][::2]
        and space["input_signatures"] == history["spatial"]["input_signatures"]
        and time["input_signatures"][1] == space["input_signatures"][0],
        "Different experiment or mismatched shared case",
    )
    ledgers = [balance(d, a) for d, a in zip(temporal, audits, strict=True)]
    result = {
        "schema": "frametrace.cg.refine.resolution.1",
        "history_digest": model.digest(history),
        "temporal": time,
        "spatial": space,
        "balances": ledgers,
        "fracture": {
            f"{d['case']['across']}-{d['case']['fluid_hz']}": fracture(d)
            for d in temporal + spatial[1:]
        },
        "calibrated": False,
        "signed_off": False,
        "convergence_proven": False,
        "simulation_updates": [],
    }
    if supports is not None:
        from .cg_refine_support import compare

        paired = compare(temporal, supports, "fluid_hz")
        result["support"] = {
            "paired": paired["paired"],
            "experiment": paired["experiment"],
            "signatures": [model.digest(r) for r in supports],
        }
    return result
