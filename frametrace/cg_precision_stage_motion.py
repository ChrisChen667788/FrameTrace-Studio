"""Rigid-body clearance checks against the OCCT B-rep, no sampled mesh proxy."""

import itertools
import math

from .cad_kernel import _cyl
from .cg_assembly_next_check import changes, clusters
from .cg_field import require
from .cg_precision_stage import (
    EPS,
    ZERO,
    Z,
    balance,
    bounds,
    distance,
    finite,
    joint,
    pose,
    seat_area,
    unit,
    valid,
    vector,
)


def gauge(hole, radius, overhang=1, offset=(0, 0)):
    require(len(offset) == 2, "销偏移量错误")
    finite(radius, overhang, *offset)
    require(radius > EPS and overhang >= 0 and hole["through"], "需要通孔及正销半径")
    x, y = (v + d for v, d in zip(hole["xy"], offset))
    a, b = hole["z"]
    return valid(_cyl(x, y, a - overhang, radius, b - a + 2 * overhang))


def tolerance(bore, shaft, eccentric=0.0, uncertainty=0.0):
    require(len(bore) == len(shaft) == 2, "需要极限直径")
    finite(*bore, *shaft, eccentric, uncertainty)
    require(
        0 < bore[0] <= bore[1]
        and 0 < shaft[0] <= shaft[1]
        and min(eccentric, uncertainty) >= 0,
        "极限尺寸错误",
    )
    lo = (bore[0] - shaft[1]) / 2 - eccentric - uncertainty
    hi = (bore[1] - shaft[0]) / 2 + uncertainty
    return {
        "low_mm": lo,
        "high_mm": hi,
        "fit": "clearance" if lo > EPS else "interference" if hi < -EPS else "review",
    }


def thermal(diameter, alpha_ppm, delta_c):
    finite(diameter, alpha_ppm, delta_c)
    hot = diameter * (1 + alpha_ppm * delta_c * 1e-6)
    require(diameter > 0 and hot > 0, "热变形超界")
    return hot


def tilt(hole, radius, offset, axis):
    """Infinite shaft, through bore. Bounding ellipse at both bore mouths."""
    finite(radius, *offset)
    dx, dy, dz = unit(axis)
    require(len(offset) == 2 and abs(dz) > EPS and radius > 0, "轴线或半径不适用")
    a, b = hole["z"]
    ends = [(offset[0] + dx / dz * z, offset[1] + dy / dz * z) for z in (0, b - a)]
    center = max(math.hypot(*e) for e in ends)
    low = hole["radius"] - center - radius / abs(dz)
    high = hole["radius"] - center - radius
    return {
        "lower_mm": low,
        "upper_mm": high,
        "exit_offset": ends[1],
        "state": "clear" if low > EPS else "clash" if high < -EPS else "uncertain",
    }


def engagement(hole, zlo, zhi):
    finite(zlo, zhi)
    require(zlo < zhi, "销轴长度无效")
    a, b = hole["z"]
    length = max(0.0, min(zhi, b) - max(zlo, a))
    return {
        "engaged_mm": length,
        "fraction": length / (b - a),
        "above_mm": max(0.0, zhi - b),
        "below_mm": max(0.0, a - zlo),
    }


def register(holes, targets, position_tol, diameter_tol):
    """Compare the actual pattern to drawing datums. Ambiguous neighbours stay unresolved."""
    finite(position_tol, diameter_tol)
    require(
        min(position_tol, diameter_tol) >= 0 and 0 < len(targets) <= 4096,
        "图样公差无效",
    )
    candidates = []
    for x, y, d in targets:
        finite(x, y, d)
        require(d > 0, "孔径无效")
        candidates.append(
            [h for h in holes if math.dist((x, y), h["xy"]) <= position_tol + EPS]
        )
    used = set()
    observations = []
    for (x, y, d), choices in zip(targets, candidates):
        if not choices:
            observations.append({"state": "missing", "xy": [x, y]})
        elif len(choices) != 1 or sum(choices[0] in pool for pool in candidates) > 1:
            observations.append({"state": "ambiguous", "xy": [x, y]})
        else:
            h = choices[0]
            used.add(h["face"])
            error = 2 * h["radius"] - d
            observations.append(
                {
                    "state": "diameter" if abs(error) > diameter_tol + EPS else "ok",
                    "face": h["face"],
                    "xy": [x, y],
                    "error_mm": error,
                    "offset_mm": math.dist((x, y), h["xy"]),
                }
            )
    return {
        "observations": observations,
        "unassigned_faces": sorted(h["face"] for h in holes if h["face"] not in used),
    }


def path_speed(s, delta, axis, angle, pivot):
    """Translation plus maximum tangential velocity per normalized time."""
    b = bounds(s)
    finite(angle)
    unit(axis)
    r = max(math.dist(c, vector(pivot)) for c in itertools.product(*zip(b[:3], b[3:])))
    return math.hypot(*vector(delta)) + abs(math.radians(angle)) * r


def stroke(
    fixed,
    moving,
    delta,
    duration=1.0,
    *,
    axis=Z,
    angle=0.0,
    pivot=ZERO,
    keepout=0.0,
    budget=200,
):
    finite(duration, keepout)
    require(
        type(budget) is int and 1 <= budget <= 10000 and duration > 0 and keepout >= 0,
        "工时或间隙参数错误",
    )
    speed = path_speed(moving, delta, axis, angle, pivot)
    t = 0.0
    for step in range(budget):
        current = pose(moving, [d * t for d in delta], axis, t * angle, pivot)
        d = distance(fixed, current)
        margin = d["gap_mm"] - keepout
        note = dict(time_s=t * duration, steps=step + 1, **d)
        if margin <= EPS:
            return note | {
                "state": "initial" if t == 0 else "limit",
                "contact": joint(fixed, current),
            }
        if t >= 1.0:
            return note | {"state": "clear"}
        # A Lipschitz bound on the change in minimum separation protects thin obstacles.
        travel = min(1.0, t + margin / speed) if speed else 1.0
        if travel <= t:
            break
        t = travel
    return note | {"state": "unresolved"}


def path(fixed, moving, legs):
    require(0 < len(legs) <= 128, "路径段数错误")
    elapsed = 0.0
    log = []
    for index, leg in enumerate(legs):
        r = stroke(fixed, moving, **leg)
        log.append(r)
        elapsed += r["time_s"]
        if r["state"] != "clear":
            return {
                "state": r["state"],
                "elapsed_s": elapsed,
                "segment": index,
                "log": log,
            }
        moving = pose(
            moving,
            leg["delta"],
            leg.get("axis", Z),
            leg.get("angle", 0.0),
            leg.get("pivot", ZERO),
        )
    return {"state": "clear", "elapsed_s": elapsed, "segment": None, "log": log}


def route(assembly, part, legs):
    require(part in assembly and len(assembly) > 1, "无活动件或无障碍件")
    contacts = []
    for name in sorted(assembly.keys() - {part}):
        r = path(assembly[name], assembly[part], legs)
        if r["state"] != "clear":
            contacts.append(r | {"obstacle": name})
    contacts.sort(key=lambda r: r["elapsed_s"])
    return {"stops": contacts, "clear": not contacts}


def egress(assembly, part, displacements, keepout=0.0):
    require(1 <= len(displacements) <= 32, "候选路线数量无效")
    options = []
    for delta in displacements:
        length = math.hypot(*vector(delta))
        require(length > EPS, "拔出位移不可为零")
        if route(assembly, part, [{"delta": delta, "keepout": keepout}])["clear"]:
            end = bounds(pose(assembly[part], delta))
            if all(
                envelope_gap(end, bounds(s)) > keepout + EPS
                for k, s in assembly.items()
                if k != part
            ):
                options.append({"mm": length, "delta": delta})
    return sorted(options, key=lambda r: r["mm"])


def envelope_gap(a, b):
    return math.hypot(*(max(0, a[i] - b[i + 3], b[i] - a[i + 3]) for i in range(3)))


def candidates(assembly, gap):
    finite(gap)
    require(gap >= 0 and 1 <= len(assembly) <= 5000, "装配规模或间隙错误")
    boxes = {k: bounds(v) for k, v in assembly.items()}
    active = []
    for key in sorted(assembly, key=lambda k: (boxes[k][0], k)):
        box = boxes[key]
        active = [a for a in active if boxes[a][3] >= box[0] - gap - EPS]
        for other in active:
            if envelope_gap(box, boxes[other]) <= gap + EPS:
                yield tuple(sorted((key, other)))
        active.append(key)


def audit(assembly, gap=0.0, seats=(), limit=10000):
    require(type(limit) is int and limit > 0, "配对预算错误")
    allowed = set()
    for pair in seats:
        require(
            len(pair) == 2 and len(set(pair)) == 2 and set(pair) <= assembly.keys(),
            "接触面声明无效",
        )
        allowed.add(tuple(sorted(pair)))
    notes = []
    issues = []
    complete = True
    for a, b in candidates(assembly, gap):
        if len(notes) >= limit:
            complete = False
            break
        r = joint(assembly[a], assembly[b]) | {"pair": [a, b]}
        if r["state"] == "clear" and r["gap_mm"] + EPS < gap:
            r["state"] = "clearance"
        if (a, b) in allowed and r["state"] == "contact":
            r["contact_area_mm2"] = seat_area(assembly[a], assembly[b])
            if r["contact_area_mm2"] > EPS:
                r["state"] = "seat"
        notes.append(r)
        if r["state"] not in ("clear", "seat"):
            issues.append(r)
    return {
        "complete": complete,
        "inspections": notes,
        "issues": issues,
        "groups": clusters(issues),
        "missing_seats": sorted(
            allowed - {tuple(r["pair"]) for r in notes if r["state"] == "seat"}
        )
        if complete
        else None,
    }


def rework(assembly, moves, gap=0.0, seats=()):
    require(moves and set(moves) <= assembly.keys(), "调整件不存在")
    before = audit(assembly, gap, seats)
    after = audit(
        assembly | {k: pose(assembly[k], **p) for k, p in moves.items()}, gap, seats
    )
    return {
        "before": before,
        "after": after,
        "delta": changes(before, after),
        "lost_seats": sorted(
            set(after["missing_seats"] or []) - set(before["missing_seats"] or [])
        ),
    }


def payload(assembly, densities):
    require(assembly and assembly.keys() == densities.keys(), "密度表不完整")
    parts = [balance(s, densities[k]) for k, s in assembly.items()]
    kg = sum(p["kg"] for p in parts)
    center = [sum(p["kg"] * p["center_mm"][i] for p in parts) / kg for i in range(3)]
    tensor = [[0.0] * 3 for _ in range(3)]
    for p in parts:
        r = [x - y for x, y in zip(p["center_mm"], center)]
        for i, j in itertools.product(range(3), repeat=2):
            tensor[i][j] += p["inertia_kg_mm2"][i][j] + p["kg"] * (
                (sum(x * x for x in r) if i == j else 0.0) - r[i] * r[j]
            )
    return {"kg": kg, "center_mm": center, "inertia_kg_mm2": tensor}


def reaction(load, span):
    a, b = span
    finite(a, b)
    require(a < b, "支点坐标错误")
    total = load["kg"] * 9.80665
    right = total * (load["center_mm"][0] - a) / (b - a)
    return {
        "left_N": total - right,
        "right_N": right,
        "uplift": not 0 <= right <= total,
    }


def closing(a, b, da, db, duration):
    """Concurrent straight strokes in the world frame, no angular component."""
    delta = [v - u for u, v in zip(vector(da), vector(db))]
    r = stroke(a, b, delta, duration)
    t = r["time_s"] / duration
    return {
        "state": r["state"],
        "time_s": r["time_s"],
        "gap_mm": r["gap_mm"],
        "left": [x + t * u for x, u in zip(r["left"], da)],
        "right": [x + t * u for x, u in zip(r["right"], da)],
    }


def stopping(study, speed_mm_s, brake_mm_s2, latency_s):
    finite(speed_mm_s, brake_mm_s2, latency_s)
    require(speed_mm_s > 0 and brake_mm_s2 > 0 and latency_s >= 0, "运动参数不合法")
    require(study["state"] in ("limit", "initial"), "没有确定限位事件")
    runout = speed_mm_s * latency_s + speed_mm_s**2 / (2 * brake_mm_s2)
    return {"runout_mm": runout, "latest_cue_s": study["time_s"] - runout / speed_mm_s}
