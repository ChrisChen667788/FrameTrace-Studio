"""Broad and narrow box checks, constant-orientation motion and fit checks."""

import math
from collections import defaultdict
from decimal import Decimal

from .cg_assembly_next import cross, dot, minus, mul, point, unit
from .industrial_review.common import integer, need, number, vector


def broad(bodies, clearance=0, budget=1000000, pair_limit=100000):
    """X sweep, then Y/Z slab rejection. Stop before assigning a truncated result as clear."""
    number(clearance, 0, 1e5 + 1)
    integer(pair_limit, 1, 100000)
    integer(budget, 1, 5000000)
    active = []
    count = 0
    pairs = []
    for body in sorted(bodies, key=lambda b: (b.bounds[0], b.id)):
        lo = body.bounds
        active = [b for b in active if b.bounds[3] + clearance >= lo[0]]
        for other in active:
            if count >= budget:
                return pairs, False, count
            count += 1
            if all(
                other.bounds[k + 3] + clearance >= lo[k]
                and lo[k + 3] + clearance >= other.bounds[k]
                for k in (1, 2)
            ):
                if len(pairs) >= pair_limit:
                    return pairs, False, count
                pairs.append(tuple(sorted((other.id, body.id))))
        active.append(body)
    return pairs, True, count


def directions(a, b):
    yield from a.axes
    yield from b.axes
    for x in a.axes:
        for y in b.axes:
            axis = cross(x, y)
            if math.hypot(*axis) > 1e-10:
                yield unit(axis)


def support(body, axis):
    return sum(abs(dot(d, axis)) * r for d, r in zip(body.axes, body.half, strict=True))


def relation(a, b, clearance=0):
    number(clearance, 0, 1e5)
    delta = minus(b.center, a.center)
    gap, witness = max(
        (abs(dot(delta, u)) - support(a, u) - support(b, u), u)
        for u in directions(a, b)
    )
    state = (
        "overlap"
        if gap < -1e-7
        else "touch"
        if gap <= 1e-7
        else "unresolved"
        if gap <= clearance + 1e-7
        else "separated"
    )
    return {
        "pair": sorted((a.id, b.id)),
        "state": state,
        "axis_gap_mm": gap,
        "axis": list(witness if dot(witness, delta) >= 0 else mul(witness, -1)),
    }


def clashes(scene, clearance=0, budget=1000000, max_pairs=10000):
    integer(max_pairs, 1, 100000)
    number(clearance, 0, 1e5)
    pairs, complete, spent = broad(
        scene.bodies.values(), clearance + 1e-7, budget, max_pairs
    )
    rows = []
    for i, j in pairs[:max_pairs]:
        row = relation(scene.bodies[i], scene.bodies[j], clearance)
        if row["state"] != "separated":
            rows.append(row)
    return {
        "assembly_sha256": scene.pin,
        "comparisons": spent,
        "candidates": len(pairs),
        "complete": complete and len(pairs) <= max_pairs,
        "issues": rows,
        "manufacturing_approved": False,
    }


def travel(a, b, da, db):
    """Analytic sweep over [0,1] for rigid translation. Axes are constant throughout."""
    need(a.id != b.id, "相同零件不可自碰")
    start, finish = 0.0, 1.0
    frozen_touch = False
    delta = minus(b.center, a.center)
    velocity = minus(vector(db), vector(da))
    for axis in directions(a, b):
        r = support(a, axis) + support(b, axis)
        v = dot(velocity, axis)
        d = dot(delta, axis)
        if v == 0:
            if abs(d) > r + 1e-9:
                return {"state": "separated"}
            frozen_touch |= abs(abs(d) - r) < 1e-9
        else:
            x, y = sorted(((-r - d) / v, (r - d) / v))
            start, finish = max(start, x), min(finish, y)
            if start > finish + 1e-10:
                return {"state": "separated"}
    if start > finish:
        return {"state": "unresolved"}
    return {
        "state": "touch" if frozen_touch or finish - start < 1e-10 else "overlap",
        "interval": [start, finish],
    }


def alignment(scene, first, second):
    """Axis mismatch and centreline offsets for two pins at explicit local sites."""

    def placed(pair):
        part, p, axis = pair
        m = scene.matrices[part]
        dr = unit(vector(axis))
        return point(m, vector(p)), tuple(dot(row[:3], dr) for row in m[:3])

    a, u = placed(first)
    b, v = placed(second)
    diff = minus(b, a)
    return {
        "acute_deg": math.degrees(math.atan2(math.hypot(*cross(u, v)), abs(dot(u, v)))),
        "lateral_mm": math.hypot(*cross(diff, u)),
        "axial_mm": dot(diff, u),
    }


def fit(shaft, bore):
    def limits(pair):
        lo, hi = (Decimal(str(number(v, 1e-7, 1e6))) for v in pair)
        need(lo <= hi, "公差带倒置")
        return lo, hi

    a, b = limits(shaft)
    c, d = limits(bore)
    return {
        "radial_mm": [float((c - b) / 2), float((d - a) / 2)],
        "state": "clearance" if c > b else "interference" if d < a else "transition",
    }


def clusters(rows):
    graph = defaultdict(set)
    for row in rows:
        u, v = row["pair"]
        graph[u].add(v)
        graph[v].add(u)
    groups = []
    while graph:
        todo = [next(iter(graph))]
        found = set()
        while todo:
            i = todo.pop()
            if i in graph:
                found.add(i)
                todo.extend(graph.pop(i))
        groups.append(sorted(found))
    return sorted(groups)


def changes(old, new):
    need(old["complete"] and new["complete"], "不能从未决批次推断干涉已解除")
    before, after = (
        {tuple(r["pair"]): r["state"] for r in report["issues"]}
        for report in (old, new)
    )
    return {
        "introduced": sorted(after.keys() - before.keys()),
        "resolved": sorted(before.keys() - after.keys()),
        "changed": [
            [list(k), before[k], after[k]]
            for k in sorted(before.keys() & after.keys())
            if before[k] != after[k]
        ],
    }


def chain(segments):
    """Worst-case axial stack. Each row is nominal, lower/upper deviations, signed direction."""
    lo = hi = nom = Decimal(0)
    need(0 < len(segments) <= 256, "空尺寸链")
    for x, a, b, s in segments:
        need(type(s) is int and s in (-1, 1), "尺寸链方向")
        x, a, b = (Decimal(str(number(k))) for k in (x, a, b))
        need(a <= b, "偏差范围错误")
        nom += s * x
        lo += min(s * (x + a), s * (x + b))
        hi += max(s * (x + a), s * (x + b))
    return {"nominal_mm": float(nom), "range_mm": [float(lo), float(hi)]}


def seat(scene, base, mount, axis):
    """Signed face-to-face axial stack gap and lateral offset for locating a component."""
    normal = unit(vector(axis))
    a, b = (scene.bodies[i] for i in (base, mount))
    delta = minus(b.center, a.center)
    return {
        "face_gap_mm": dot(delta, normal) - support(a, normal) - support(b, normal),
        "center_offset_mm": math.hypot(*cross(delta, normal)),
    }
