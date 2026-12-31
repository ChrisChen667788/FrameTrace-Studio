"""Observed profiles in a fixed datum frame, and lens-specific dial correction."""

import math
from itertools import pairwise

from ..industrial_review.common import (
    fields,
    ident,
    items,
    need,
    number,
    outcome,
    vector,
)


def profile(d):
    """Opposing samples estimate centres. Distances are to the stated nominal cone."""
    fields(
        d,
        "station_mm start_radius_mm end_radius_mm tolerance_mm position_tol_mm axis_tol_deg",
    )
    r0 = number(d["start_radius_mm"], 0.001, 10000)
    r1 = number(d["end_radius_mm"], 0.001, 10000)
    tol = number(d["tolerance_mm"], 0, 1000)
    pos = number(d["position_tol_mm"], 0, 1000)
    max_angle = number(d["axis_tol_deg"], 0, 90)
    rings = []
    for row in items(d["station_mm"], 64, 2):
        fields(row, "z points_xy")
        z = number(row["z"])
        need(not rings or z > rings[-1]["z"], "截面高度逆序")
        pts = [vector(p, 2) for p in items(row["points_xy"], 512, 8)]
        need(len(pts) % 2 == 0, "须提供成对径向采样")
        angles = [math.atan2(y, x) % math.tau for x, y in pts]
        n = len(pts) // 2
        for i, t in enumerate(angles):
            step = (angles[(i + 1) % len(pts)] - t) % math.tau
            need(abs(step - math.pi / n) < math.pi / (2 * n), "采样角顺序或覆盖不连续")
            need(
                abs((angles[(i + n) % len(pts)] - t) % math.tau - math.pi) < 0.15,
                "对径采样不成对",
            )
        centre = [math.fsum(v) / len(pts) for v in zip(*pts)]
        rings.append(
            {
                "z": z,
                "observations": pts,
                "centre_xy_mm": centre,
                "diametric_position_mm": 2 * math.hypot(*centre),
            }
        )
    height = rings[-1]["z"] - rings[0]["z"]
    need(height >= 0.001, "量测高度不足")
    slope = (r1 - r0) / height
    failed = []
    for ring in rings:
        target = r0 + slope * (ring["z"] - rings[0]["z"])
        points = ring.pop("observations")
        dev = [(math.hypot(x, y) - target) / math.hypot(1, slope) for x, y in points]
        ring.update(
            nominal_radius_mm=target,
            peak_normal_mm=max(map(abs, dev)),
            radial_range_mm=max(math.hypot(*p) for p in points)
            - min(math.hypot(*p) for p in points),
            outside=[i for i, v in enumerate(dev) if abs(v) > tol],
        )
        if ring["outside"] or ring["diametric_position_mm"] > pos:
            failed.append(ring["z"])
    tilt = math.degrees(
        math.atan2(
            math.dist(rings[0]["centre_xy_mm"], rings[-1]["centre_xy_mm"]), height
        )
    )
    issues = []
    if failed:
        issues.append("截面轮廓或中心位置超差")
    if tilt > max_angle:
        issues.append("两端采样中心连线倾角超差")
    return outcome(
        issues,
        rings=rings,
        failed_z_mm=failed,
        tilt_deg=tilt,
        scope="已对正基准的近均匀对径截面，报告到名义圆锥延伸面法向距离，不等同于完整面或最小区域法形位认证。",
    )


def dial(d):
    fields(d, "camera glass centre_px clockwise marks pointer_px checks tolerance")
    ident(d["camera"])
    ident(d["glass"])
    centre = vector(d["centre_px"], 2)
    clockwise = d["clockwise"]
    need(type(clockwise) is bool, "方向缺失")
    limit = number(d["tolerance"], 0)

    def angle(p):
        u, v = vector(p, 2)
        x, y = u - centre[0], v - centre[1]
        need(math.hypot(x, y) >= 5, "指针距中心过近")
        return math.degrees(math.atan2(y if clockwise else -y, x))

    table = []
    for row in items(d["marks"], 256, 3):
        fields(row, "xy value")
        t = angle(row["xy"])
        val = number(row["value"])
        if not table:
            start = t
        u = (t - start) % 360
        need(
            not table or (1e-5 < u - table[-1][0] < 180 and val > table[-1][1]),
            "刻度缺失或方向不一致",
        )
        table.append((u, val))

    def read(p):
        u = (angle(p) - start) % 360
        for (a, x), (b, y) in pairwise(table):
            if a <= u <= b:
                return x + (y - x) * (u - a) / (b - a)
        raise ValueError("读数不在实测刻度范围内")

    holdouts = []
    known = {tuple(row["xy"]) for row in d["marks"]}
    for check in items(d["checks"], 128, 2):
        fields(check, "xy value")
        obs = read(check["xy"])
        xy = tuple(check["xy"])
        need(xy not in known, "检查点重复或与标定点重合")
        known.add(xy)
        holdouts.append(abs(obs - number(check["value"])))
    issues = ["留出点读数超差，请重新标定"] if max(holdouts) > limit else []
    return outcome(
        issues,
        reported_value=None if issues else read(d["pointer_px"]),
        calibration=table,
        holdout_errors=holdouts,
        maximum_error=max(holdouts),
        scope="按同一机位、玻璃与指针深度的实测刻度分段插值，吸收固定视角下非线性偏差。变更后必须重标，不推断折射率。",
    )
