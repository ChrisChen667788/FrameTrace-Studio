"""Read-only SPH velocity probes. Never change solver density or pair forces."""

from math import dist, fsum, hypot, isfinite, pi, sqrt

from . import cg_fluid as sph
from .cg_fluid_audit import audit, config, restore
from .cg_refine import digest


def velocity(liquid, point, omit=None):
    """Volume-weighted, zeroth-moment-normalised interpolation.

    A point with no kernel support is unknown. Do not turn it into a sample
    of still water. Omit one velocity to check predictions against saved data.
    """
    if len(point) != 3 or not all(isfinite(v) for v in point):
        raise ValueError("Invalid probe position")
    h = liquid.dx
    scale = liquid.mass / (pi * h**3)
    weights = []
    for i in sph.near(liquid.bins, point, 2 * h):
        if i == omit:
            continue
        w = scale * sph.kernel(dist(point, liquid.p[i]) / h) / liquid.rho[i]
        if w > 0:
            weights.append((i, w))
    moment = fsum(w for i, w in weights)
    if moment <= 1e-12:
        return None
    raw = tuple(fsum(w * liquid.v[i][axis] for i, w in weights) for axis in range(3))
    return {
        "moment": moment,
        "neighbors": len(weights),
        "raw_mps": raw,
        "normalized_mps": tuple(u / moment for u in raw),
    }


def _summary(rows):
    supported = [r for r in rows if r is not None]
    result = {"total": len(rows), "unsupported": len(rows) - len(supported)}
    if supported:
        result["minimum_support"] = min(x[0] for x in supported)
        for i, key in ((1, "raw_rms_mps"), (2, "normalized_rms_mps")):
            result[key] = sqrt(fsum(row[i] ** 2 for row in supported) / len(supported))
    return result


def report(doc):
    """Hide each velocity once, retaining positions and densities. No future frames."""
    checked = audit(doc)
    case = config(doc)
    groups = {"near_wall": [], "other": []}
    records = []
    for row in doc["frames"]:
        _, _, liq = restore(case, row)
        h = liq.dx
        for i, (p, v) in enumerate(zip(liq.p, liq.v, strict=True)):
            group = (
                "near_wall"
                if min(1 - hypot(*p[:2]), 0.5 - abs(p[2])) < 2 * h
                else "other"
            )
            sample = velocity(liq, p, omit=i)
            groups[group].append(
                None
                if sample is None
                else (
                    sample["moment"],
                    dist(v, sample["raw_mps"]),
                    dist(v, sample["normalized_mps"]),
                )
            )
        nearest = min(liq.pairs, key=lambda x: x[2], default=None)
        records.append(
            {
                "t": row["t"],
                "pair_count": len(liq.pairs),
                "nearest_in_support_m": nearest[2] if nearest else None,
                "nearest_in_support_h": nearest[2] / h if nearest else None,
                "nearest_pair": list(nearest[:2]) if nearest else None,
                "pairs_below_tenth_spacing": sum(p[2] < 0.1 * h for p in liq.pairs),
                "cfl": (sph.SOUND + max(hypot(*v) for v in liq.v)) * liq.dt / h,
                "density_ratio": max(liq.rho) / sph.RHO,
            }
        )
    return {
        "schema": "frametrace.cg.fluid.probe.1",
        "source_digest": digest(doc),
        "frames": checked["frames"],
        "leave_one_velocity_out": {k: _summary(v) for k, v in groups.items()},
        "samples": records,
        # Relative proximity is a review heuristic, not a calibrated stop rule.
        "proximity_review_s": [
            r["t"] for r in records if r["pairs_below_tenth_spacing"]
        ],
        "substep_cfl_margin": sph.CFL_LIMIT - doc["stats"]["max_cfl"],
        "substep_density_margin": sph.COMPRESSION_LIMIT
        - doc["stats"]["max_density_ratio"],
        "simulation_updates": [],
        "calibrated": False,
        "signed_off": False,
    }
