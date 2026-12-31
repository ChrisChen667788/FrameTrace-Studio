"""Continuous proximity of rigid ideal capsules (zero half-length means sphere).

For each key interval both centres move linearly. A rod can also rotate around
a fixed local pivot at its centre with unwrapped linearly varying angle.  Every
point travels at most centre speed + half-length * angular speed.  The sum for
a pair bounds the variation in minimum separation, independent of changing
closest points.  Positive separation is accepted only by a whole-interval
bound. A sample at contact does not establish penetration.
"""

import math
from itertools import pairwise

from ..advisor.plant import plant_clearance
from .common import (
    distance_to_segment,
    fields,
    ident,
    integer,
    items,
    need,
    number,
    outcome,
    unit,
    vector,
)
from .paths import _rotate


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def _cross(a, b):
    return [a[i - 2] * b[i - 1] - a[i - 1] * b[i - 2] for i in range(3)]


def _dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b))


def segment_distance(a, b, c, d):
    boundary = min(
        distance_to_segment(p, x, y)
        for p, x, y in ((a, c, d), (b, c, d), (c, a, b), (d, a, b))
    )
    u, v, w = _sub(b, a), _sub(d, c), _sub(c, a)
    n = _cross(u, v)
    norm = math.hypot(*n)
    lu, lv = math.hypot(*u), math.hypot(*v)
    if not lu or not lv:
        return boundary
    # Near-parallel segments can cancel in projection. Do not use an
    # ill-conditioned interior estimate to certify separation.
    if norm <= 1e-8 * lu * lv:
        if norm == 0:
            return boundary
        return None
    s = _dot(_cross(w, v), n) / (norm * norm)
    t = _dot(_cross(w, u), n) / (norm * norm)
    if 0 <= s <= 1 and 0 <= t <= 1:
        return min(boundary, abs(_dot(w, n)) / norm)
    return boundary


def _body(row):
    fields(row, "id radius_mm half_length_mm unit_axis spin_axis")
    radius = number(row["radius_mm"], 0.001, 10000)
    length = number(row["half_length_mm"], 0, 10000)
    need(length == 0 or length >= 0.001, "极短杆件须复核，球体请使用零半长")
    return {
        "name": ident(row["id"]),
        "radius": radius,
        "half": length,
        "axis": unit(vector(row["unit_axis"])),
        "spin": unit(vector(row["spin_axis"])),
    }


def _at(body, a, b, u):
    centre = [p + u * (q - p) for p, q in zip(a[0], b[0])]
    angle = math.radians(a[1] + u * (b[1] - a[1]))
    axis = _rotate(body["axis"], body["spin"], angle)
    return [
        [x + direction * body["half"] * v for x, v in zip(centre, axis)]
        for direction in (-1, 1)
    ]


def collision(d):
    fields(d, "bodies keys clearance_mm uncertainty_mm budget resolution_frames")
    bodies = [_body(row) for row in items(d["bodies"], 2, 2)]
    ids = [b["name"] for b in bodies]
    need(ids[0] != ids[1], "请提供两个独立部件")
    clearance = number(d["clearance_mm"], 0, 10000)
    margin = number(d["uncertainty_mm"], 0.0001, 1000)
    limit = integer(d["budget"], 1, 8192)
    resolution = number(d["resolution_frames"], 1e-5, 1)
    keys = []
    for row in items(d["keys"], 120, 2):
        fields(row, "frame poses")
        time = integer(row["frame"])
        poses = row["poses"]
        need(type(poses) is dict and set(poses) == set(ids), "关键帧的部件身份不一致")
        values = []
        for key in ids:
            pose = fields(poses[key], "centre_mm angle_deg")
            point = vector(pose["centre_mm"])
            need(max(map(abs, point)) <= 100000, "坐标超出数值分析范围")
            values.append((point, number(pose["angle_deg"], -36000, 36000)))
        need(not keys or keys[-1][0] < time, "关键帧时间必须严格递增")
        keys.append((time, values))
    # Keep the analytical enclosing-sphere screen visible as a deliberately
    # conservative benchmark. It never overrides the capsule result.
    broad = plant_clearance(
        {
            "radius_a_mm": bodies[0]["radius"] + bodies[0]["half"],
            "radius_b_mm": bodies[1]["radius"] + bodies[1]["half"],
            "required_mm": clearance,
            "keys": [
                {"frame": t, "a": list(a[0]), "b": list(b[0])} for t, (a, b) in keys
            ],
        }
    )
    used = 0
    hits = []
    unknown = []
    separated = []
    first_bound = None
    minimum = sum(b["radius"] for b in bodies)
    for (t0, left), (t1, right) in pairwise(keys):
        travel = math.fsum(
            math.dist(p[0], q[0]) + body["half"] * abs(math.radians(q[1] - p[1]))
            for body, p, q in zip(bodies, left, right)
        )
        stack = [(t0, t1)]
        while stack:
            lo, hi = stack.pop()
            if used >= limit:
                unknown.append([lo, hi, "budget"])
                continue
            used += 1
            mid = (lo + hi) / 2
            centres = [
                _at(b, p, q, (mid - t0) / (t1 - t0))
                for b, p, q in zip(bodies, left, right)
            ]
            dist = segment_distance(*centres[0], *centres[1])
            if dist is None:
                unknown.append([lo, hi, "near_parallel"])
                continue
            gap = dist - minimum
            drift = travel * (hi - lo) / (2 * (t1 - t0))
            if gap - drift - margin > clearance:
                separated.append([lo, hi, gap - drift - margin])
                continue
            if gap + margin < clearance:
                hits.append(
                    {
                        "frame": mid,
                        "gap_mm": gap,
                        "kind": "penetration" if gap + margin < 0 else "clearance",
                    }
                )
                # The right side cannot contain the first contact of this
                # segment. Leave it explicit as unmeasured, never mark clear.
                if first_bound is not None or hi - lo <= resolution:
                    first_bound = first_bound if first_bound is not None else lo
                    unknown.append([lo, hi, "witness_only"])
                    continue
                unknown.append([mid, hi, "after_witness"])
                stack.append((lo, mid))
            elif hi - lo <= resolution or travel == 0:
                unknown.append([lo, hi, "precision_or_contact"])
            else:
                stack.extend([(mid, hi), (lo, mid)])
    hits.sort(key=lambda hit: hit["frame"])
    unknown.sort()
    exhausted = any(row[2] == "budget" for row in unknown)
    issues = []
    if hits:
        issues.append("已有净距不足见证，请停用此轨迹")
    if exhausted:
        issues.append("预算耗尽，剩余区间未决")
    elif unknown and not hits:
        issues.append("触界或精度不足，未能排除干涉")
    bracket = None
    if hits:
        first = hits[0]["frame"]
        bracket = [min([a for a, _, _ in unknown if a <= first] + [first]), first]
    return outcome(
        issues,
        uncertain=exhausted or (not hits and bool(unknown)),
        pair=ids,
        enclosing_spheres=broad,
        algorithm="rigid-capsule/lipschitz-v1",
        resolution_frames=resolution,
        uncertainty_mm=margin,
        clearance_mm=clearance,
        budget=limit,
        used=used,
        exhausted=exhausted,
        witness=hits,
        first_violation_bracket=bracket,
        unresolved=unknown,
        separated_intervals=separated,
        scope="理想球体与胶囊体，仅支持中心直线插值和定轴转动。见证后的区间不作完整覆盖声明，非任意实体认证。",
    )
