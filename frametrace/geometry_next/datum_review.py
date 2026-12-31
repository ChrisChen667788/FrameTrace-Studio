"""Four corresponding datums, six signed screen bases and independent residuals."""

from __future__ import annotations

import math
from itertools import combinations

from ..production import need, real

# (signed one-based index of right axis, signed one-based index of down axis).
AXES = {
    "front": (1, -3),
    "back": (-1, -3),
    "right": (2, -3),
    "left": (-2, -3),
    "top": (1, -2),
    "bottom": (1, 2),
}
LABELS = {
    "front": "前",
    "back": "后",
    "right": "右",
    "left": "左",
    "top": "上",
    "bottom": "下",
}
NAMES = "ABCD"


def _vector(values, n):
    need(type(values) is list and len(values) == n, f"每个点需要 {n} 个坐标")
    return [real(v) for v in values]


def _points(points, n):
    need(
        type(points) is list and len(points) == 4, "请按 A、B、C、D 顺序提供四个基准点"
    )
    return [_vector(p, n) for p in points]


def _delta(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def _triple(vectors):
    u, v, w = vectors
    return math.fsum(
        u[i] * (v[(i + 1) % 3] * w[(i + 2) % 3] - v[(i + 2) % 3] * w[(i + 1) % 3])
        for i in range(3)
    )


def _volume(points):
    triple = _triple([_delta(p, points[0]) for p in points[1:]])
    # Choose a scale independent of which of the four points happened to be first.
    span = max(math.dist(a, b) for a, b in combinations(points, 2))
    need(abs(triple) > span**3 * 1e-10, "四点基准退化，可能共面、重合或接近共面")
    return triple / 6


def compare_datums(reference, export, tolerance_mm):
    a, b = _points(reference, 3), _points(export, 3)
    tol = real(tolerance_mm, 0, 1e9)
    va, vb = _volume(a), _volume(b)
    mirrored = (va < 0) != (vb < 0)
    shifts = [_delta(y, x) for x, y in zip(a, b)]
    offsets = [math.hypot(*d) for d in shifts]
    lines = []
    for i, j in combinations(range(4), 2):
        before = math.dist(a[i], a[j])
        after = math.dist(b[i], b[j])
        delta = after - before
        lines.append(
            {
                "pair": NAMES[i] + NAMES[j],
                "reference_mm": before,
                "export_mm": after,
                "delta_mm": delta,
                "exceeded": abs(delta) > tol,
            }
        )
    span = max(abs(row["delta_mm"]) for row in lines)
    moved = [NAMES[i] for i, r in enumerate(offsets) if r > tol]
    issues = []
    if mirrored:
        issues.append("四点有向体积反号，导出坐标发生镜像")
    if span > tol:
        issues.append("基线长度超差，请核对缩放、形变或点位对应关系")
    if moved:
        issues.append("基准位移超差 · " + "、".join(moved))
    translation = all(math.dist(s, shifts[0]) <= tol for s in shifts)
    return {
        "reference_volume_mm3": va,
        "export_volume_mm3": vb,
        "mirrored": mirrored,
        "offset_mm": offsets,
        "displacements_mm": shifts,
        "translated": bool(moved and translation and not mirrored and span <= tol),
        "max_span_error_mm": span,
        "baselines": lines,
        "issues": issues,
        "tolerance_mm": tol,
        "state": "blocked" if issues else "review",
        "manufacturing_approved": False,
    }


def world_points(export, matrix):
    """Accept a proper rigid transform only. Never silently normalize a scaled or reflected frame."""
    points = _points(export, 3)
    need(type(matrix) is list and len(matrix) == 4, "装配变换需为 4 × 4 矩阵")
    rows = [_vector(row, 4) for row in matrix]
    need(rows[-1] == [0, 0, 0, 1], "齐次矩阵末行应为 0,0,0,1")
    r = [row[:3] for row in rows[:3]]
    for i, u in enumerate(r):
        for j, v in enumerate(r):
            value = math.fsum(x * y for x, y in zip(u, v))
            need(
                abs(value - int(i == j)) <= 1e-8,
                "装配坐标系含缩放或剪切，不可作为刚体配准",
            )
    need(abs(_triple(r) - 1) <= 2e-8, "装配变换包含镜像，请先核对坐标系手性")
    return [
        [math.fsum([row[3], *(x * y for x, y in zip(row[:3], p))]) for row in rows[:3]]
        for p in points
    ]


def _project(point, origin, center, scale, basis):
    diff = _delta(point, origin)
    return [
        c + scale * (1 if axis > 0 else -1) * diff[abs(axis) - 1]
        for axis, c in zip(basis, center)
    ]


def compare(reference, export, views, tolerance_mm, tolerance_px):
    out = compare_datums(reference, export, tolerance_mm)
    tol = real(tolerance_px, 0, 1e6)
    need(
        type(views) is dict and views.keys() == AXES.keys(),
        "前、后、左、右、上、下六个正交视图必须完整且唯一",
    )
    rows = []
    for name, basis in AXES.items():
        camera = views[name]
        need(
            type(camera) is dict
            and set(camera) == {"center_px", "origin_mm", "px_per_mm", "points_px"},
            f"请核对{LABELS[name]}视图的标定与四个像素点",
        )
        center = _vector(camera["center_px"], 2)
        origin = _vector(camera["origin_mm"], 3)
        scale = real(camera["px_per_mm"], 1e-9, 1e6)
        for i, observed in enumerate(_points(camera["points_px"], 2)):
            expected = _project(reference[i], origin, center, scale, basis)
            predicted = _project(export[i], origin, center, scale, basis)
            error = math.dist(observed, expected)
            camera_error = math.dist(observed, predicted)
            rows.append(
                {
                    "view": name,
                    "datum": i,
                    "point": NAMES[i],
                    "reference_px": expected,
                    "export_px": predicted,
                    "observed_px": observed,
                    "error_px": error,
                    "exceeded": error > tol,
                    "camera_error_px": camera_error,
                    "camera_exceeded": camera_error > tol,
                }
            )
    design_errors = [row for row in rows if row["exceeded"]]
    export_errors = [row for row in rows if row["camera_exceeded"]]
    if design_errors == export_errors:
        groups = [("设计和导出", design_errors)]
    else:
        groups = [("设计", design_errors), ("导出", export_errors)]
    for label, failures in groups:
        if failures:
            names = "、".join(LABELS[r["view"]] + r["point"] for r in failures)
            out["issues"].append(f"实测投影偏离{label}基准 · {names}")
    out.update(
        projections=rows,
        failed_projections=sum(r["exceeded"] or r["camera_exceeded"] for r in rows),
        tolerance_px=tol,
        state="blocked" if out["issues"] else "review",
        max_error_px=max(r["error_px"] for r in rows),
        max_camera_error_px=max(r["camera_error_px"] for r in rows),
    )
    return out
