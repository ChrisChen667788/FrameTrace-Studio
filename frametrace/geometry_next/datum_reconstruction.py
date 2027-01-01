"""Recover marker coordinates and consistency from measured orthographic pixels only."""

import math
from itertools import combinations

from .datum_review import AXES, NAMES, _triple


def recover(views, reference, pixels):
    """Call only after datum_review.compare has checked all six inputs."""
    points = []
    inconsistent = []
    recovered = []
    for i, name in enumerate(NAMES):
        point = []
        axes = []
        for k, dimension in enumerate("XYZ"):
            samples = []
            for view, basis in AXES.items():
                if k + 1 not in map(abs, basis):
                    continue
                camera = views[view]
                j = next(n for n, v in enumerate(basis) if abs(v) == k + 1)
                px = camera["points_px"][i][j] - camera["center_px"][j]
                scale = camera["px_per_mm"]
                value = (
                    camera["origin_mm"][k] + (1 if basis[j] > 0 else -1) * px / scale
                )
                samples.append((view, value, pixels / scale))
            lo = max(v - e for _, v, e in samples)
            hi = min(v + e for _, v, e in samples)
            common = lo <= hi or math.isclose(lo, hi, rel_tol=1e-14, abs_tol=1e-12)
            if not common:
                inconsistent.append(name + "." + dimension)
            weights = [views[v]["px_per_mm"] ** 2 for v, _, _ in samples]
            fit = math.fsum(
                w * x for w, (_, x, _) in zip(weights, samples, strict=True)
            ) / math.fsum(weights)
            point.append(fit)
            axes.append(
                {
                    "axis": dimension,
                    "measurements_mm": {v: x for v, x, _ in samples},
                    "common_mm": [min(lo, hi), max(lo, hi)] if common else None,
                    "fit_mm": fit,
                    "spread_mm": max(x for _, x, _ in samples)
                    - min(x for _, x, _ in samples),
                }
            )
        recovered.append(point)
        points.append(
            {
                "point": name,
                "position_mm": point,
                "axes": axes,
                "shift_mm": [v - r for v, r in zip(point, reference[i], strict=True)],
            }
        )
    lines = []
    for i, j in combinations(range(4), 2):
        measured = math.dist(recovered[i], recovered[j])
        ref = math.dist(reference[i], reference[j])
        lines.append(
            {
                "pair": NAMES[i] + NAMES[j],
                "recovered_mm": measured,
                "delta_mm": measured - ref,
            }
        )

    def determinant(data):
        return _triple(
            [[x - y for x, y in zip(p, data[0], strict=True)] for p in data[1:]]
        )

    triple = determinant(recovered)
    scale = max(l["recovered_mm"] for l in lines)
    reliable = not inconsistent and abs(triple) > scale**3 * 1e-10
    return {
        "points": points,
        "baselines": lines,
        "inconsistent_axes": inconsistent,
        "mirror_suspected": triple * determinant(reference) < 0 if reliable else None,
        "signed_volume_mm3": triple / 6,
        "source": "orthographic_pixels",
        "manufacturing_approved": False,
    }
