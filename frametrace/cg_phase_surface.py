"""Vertical intersections of a union of balls clipped by a cylindrical drum.

These are geometric supports of SPH samples, not reconstructed plant droplets.
No one-way visual data are ever fed back into the dynamics.
"""

from collections import defaultdict
from itertools import pairwise, product
from math import ceil, dist, floor, fsum, hypot, isfinite, sqrt

from .cg_field import require
from .cg_fluid import key, near
from .cg_fluid_audit import audit
from .cg_refine import digest

DEFAULT_RADIUS = sqrt(3) / 2


def _components(points, r):
    """Connect overlapping support balls in space, not just along one ray."""
    parent = list(range(len(points)))

    def find(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cells = defaultdict(list)
    width = 2 * r
    for i, p in enumerate(points):
        for j in near(cells, p, width):
            if dist(p, points[j]) <= width:
                a, b = find(i), find(j)
                parent[max(a, b)] = min(a, b)
        cells[key(p, width)].append(i)
    return [find(i) for i in range(len(points))]


def layers(points, h, samples=24, radius_h=DEFAULT_RADIUS):
    """Sparse segments [z-major index, lower y, upper y, component id]."""
    require(
        type(h) in (int, float)
        and 0 < h <= 1
        and type(samples) is int
        and 4 <= samples <= 96
        and type(radius_h) in (int, float)
        and 0.5 <= radius_h <= 1,
        "Bad support or grid",
    )
    require(
        0 < len(points) <= 8192
        and all(
            len(p) == 3
            and all(type(v) in (int, float) and isfinite(v) for v in p)
            and hypot(*p[:2]) <= 1
            and abs(p[2]) <= 0.5
            for p in points
        ),
        "Outside cylinder",
    )
    r = radius_h * h
    roots = _components(points, r)
    columns = defaultdict(list)
    n = samples
    for (px, py, pz), root in zip(points, roots, strict=True):
        xs = range(max(0, floor(n * (px - r + 1))), min(2 * n, ceil(n * (px + r + 1))))
        zs = range(max(0, floor(n * (pz - r + 0.5))), min(n, ceil(n * (pz + r + 0.5))))
        for j, i in product(zs, xs):
            x, z = (i + 0.5) / n - 1, (j + 0.5) / n - 0.5
            q = r * r - ((px - x) ** 2 + (pz - z) ** 2)
            if q <= 0:
                continue
            half = sqrt(q)
            limit = sqrt(1 - x * x)
            lo, hi = max(-limit, py - half), min(limit, py + half)
            if hi > lo:
                columns[j * 2 * n + i].append((lo, hi, root))
    spans = []
    multi = reentrant = detached = 0
    gaps = []
    for idx, raw in sorted(columns.items()):
        merged = []
        for lo, hi, root in sorted(raw):
            if merged and lo <= merged[-1][1]:
                require(
                    root == merged[-1][2],
                    "Overlapping intervals have disconnected supports",
                )
                merged[-1][1] = max(merged[-1][1], hi)
            else:
                merged.append([lo, hi, root])
        spans.extend([[idx, *seg] for seg in merged])
        if len(merged) > 1:
            multi += 1
            roots_here = {item[2] for item in merged}
            reentrant += int(len(roots_here) < len(merged))
            detached += int(len(roots_here) > 1)
            gaps.extend(b[0] - a[1] for a, b in pairwise(merged))
    return {
        "segments": spans,
        "components": len(set(roots)),
        "supported_columns": len(columns),
        "multi_columns": multi,
        "same_component_return": reentrant,
        "different_components": detached,
        "gap_m3": fsum(gaps) / n**2,
        "largest_gap_m": max(gaps, default=0.0),
        "union_m3": fsum(hi - lo for _, lo, hi, _ in spans) / n**2,
    }


def report(reference, samples=24, radius_h=DEFAULT_RADIUS):
    audit(reference)
    require(samples in (24, 48), "Use the standard two grid spacings")
    rows = []
    for frame in reference["frames"]:
        row = layers(
            [p[:3] for p in frame["fluid"]], reference["dx"], samples, radius_h
        )
        row["t"] = frame["t"]
        rows.append(row)
    return {
        "schema": "frametrace.cg.phase.surface.1",
        "source_digest": digest(reference),
        "x_columns": 2 * samples,
        "z_rows": samples,
        "radius_h": radius_h,
        "radius_m": radius_h * reference["dx"],
        "frames": rows,
        "frames_with_multiple_layers": sum(r["multi_columns"] > 0 for r in rows),
        "frames_with_return": sum(r["same_component_return"] > 0 for r in rows),
        "frames_with_disconnected_layers": sum(
            r["different_components"] > 0 for r in rows
        ),
        "peak_gap_frame": max(range(len(rows)), key=lambda i: rows[i]["gap_m3"]),
        "simulation_updates": [],
        "calibrated": False,
        "signed_off": False,
    }


def _returns(frame, h):
    """Vertical voids between consecutive segments of one connected component."""
    result = defaultdict(list)
    for a, b in pairwise(frame["segments"]):
        if a[0] == b[0] and a[3] == b[3] and b[1] - a[2] >= h:
            result[a[0]].append((a[2], b[1]))
    return result


def _persistent(coarse, dense, wide, h):
    low, fine, large = (_returns(r, h) for r in (coarse, dense, wide))
    items = []
    for cell, spans in low.items():
        z, x = divmod(cell, 48)
        for a, b in spans:
            for dz, dx in product((0, 1), repeat=2):
                j = (2 * z + dz) * 96 + 2 * x + dx
                if j not in fine or j not in large:
                    continue
                for (u, v), (p, q) in product(fine[j], large[j]):
                    lo, hi = max(a, u, p), min(b, v, q)
                    if hi - lo >= 0.5 * h:
                        items.append([cell, j, lo, hi])
    return items


def screen(reference):
    """Sensitivity screen, never a certified count of droplets or waves."""
    audit(reference)
    h = reference["dx"]
    candidates = []
    for frame in reference["frames"]:
        points = [p[:3] for p in frame["fluid"]]
        matches = _persistent(
            layers(points, h, 24), layers(points, h, 48), layers(points, h, 48, 1.0), h
        )
        if matches:
            candidates.append({"t": frame["t"], "overlaps": matches})
    return {
        "schema": "frametrace.cg.phase.screen.1",
        "source_digest": digest(reference),
        "min_gap_m": h,
        "min_shared_gap_m": 0.5 * h,
        "candidates": candidates,
        "frames_checked": len(reference["frames"]),
        "calibrated": False,
        "signed_off": False,
    }
