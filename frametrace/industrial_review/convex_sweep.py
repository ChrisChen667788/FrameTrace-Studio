"""Continuous SAT for two indexed convex solids in piecewise linear translation only."""

from fractions import Fraction
from itertools import pairwise
from math import gcd, isqrt, lcm

from ..geometry_next.self_contact import cross, dot, sub
from ..geometry_next.winding import review
from .common import digest, fields, ident, integer, items, need, number, outcome, vector


def primitive(v):
    scale = gcd(*v)
    if not scale:
        return None
    if next(x for x in v if x) < 0:
        scale = -scale
    return tuple(x // scale for x in v)


def _solid(points, faces):
    normals = set()
    edges = set()
    for face in faces:
        a, b, c = [points[i] for i in face]
        n = primitive(cross(sub(b, a), sub(c, a)))
        if not n:
            return None
        support = dot(a, n)
        coords = [dot(p, n) for p in points]
        if min(coords) < support < max(coords):
            return None
        normals.add(n)
        edges.update(primitive(v) for v in (sub(a, b), sub(b, c), sub(c, a)))
    return normals, edges


def _axes(points, solids, pad):
    (na, ea), (nb, eb) = solids
    axes = na | nb
    for a in ea:
        for b in eb:
            axis = primitive(cross(a, b))
            if axis:
                axes.add(axis)
    # Include diagonals from triangulated faces. Extra directions cannot remove
    # any true intersection. Limit projection work separately from key changes.
    if len(axes) * sum(map(len, points)) > 2_000_000:
        return None
    intervals = []
    for axis in sorted(axes):
        a, b = ([dot(p, axis) for p in body] for body in points)
        lower = min(b) - max(a)
        upper = max(b) - min(a)
        # Positive required gap uses a conservative axis halo, never a claim
        # of Euclidean proximity when all enlarged projections overlap.
        q = pad * pad * dot(axis, axis)
        margin = isqrt(q - 1) + 1 if q else 0
        intervals.append((axis, lower, upper, margin))
    return intervals


def _window(axes, start, finish, padded=False):
    enter, leave = Fraction(0), Fraction(1)
    witness = None
    tangent = False
    step = sub(finish, start)
    for axis, low, high, margin in axes:
        if padded:
            low -= margin
            high += margin
        pos, speed = dot(start, axis), dot(step, axis)
        if not speed:
            if not low <= pos <= high:
                return None
            tangent |= pos in (low, high)
            continue
        u, v = sorted((Fraction(low - pos, speed), Fraction(high - pos, speed)))
        if u > enter:
            enter = u
            witness = axis
        leave = min(leave, v)
        if leave < enter:
            return None
    return enter, leave, tangent or enter == leave, witness


def _interval(result, left, right):
    first, last, _, axis = result
    times = [left + (right - left) * t for t in (first, last)]
    return {
        "frames": [float(t) for t in times],
        "exact_frames": list(map(str, times)),
        "entry_axis": None if axis is None else list(map(str, axis)),
    }


def sweep(data):
    """Use X204-compatible millimetre meshes. No implicit rotation or convexification."""
    fields(data, "bodies keys clearance_mm uncertainty_mm budget")
    bodies = items(data["bodies"], 2, 2)
    ids = []
    meshes = []
    values = []
    unsafe = None
    for b in bodies:
        fields(b, "id mesh")
        ids.append(ident(b["id"]))
        mesh = fields(b["mesh"], "points_mm triangles")
        items(mesh["points_mm"], 10000, 4)
        items(mesh["triangles"], 20000, 4)
        if len(mesh["points_mm"]) > 128 or len(mesh["triangles"]) > 256:
            unsafe = "mesh_budget"
        else:
            audit = review(mesh)
            if audit["state"] != "review":
                unsafe = "invalid_shell"
            values.extend(x for p in mesh["points_mm"] for x in p)
        meshes.append(mesh)
    need(ids[0] != ids[1], "请指定不同部件")
    budget = integer(data["budget"], 1, 1_000_000)
    clearance = number(data["clearance_mm"], 0, 10000)
    uncertainty = number(data["uncertainty_mm"], 0, 1000)
    values.extend((clearance, uncertainty))
    keys = []
    for row in items(data["keys"], 120, 2):
        fields(row, "frame poses")
        t = integer(row["frame"])
        need(not keys or t > keys[-1][0], "关键帧时间必须严格递增")
        poses = row["poses"]
        need(type(poses) is dict and set(poses) == set(ids), "姿态和零件不匹配")
        positions = []
        rotation = False
        for name in ids:
            pose = fields(poses[name], "translation_mm angle_deg")
            offset = vector(pose["translation_mm"])
            rotation |= number(pose["angle_deg"], -36000, 36000) != 0
            positions.append(offset)
            values.extend(offset)
        keys.append((t, positions, rotation))

    def summary(rows, used, total):
        pending = [r["segment"] for r in rows if r["state"] == "unresolved"]
        hits = [r for r in rows if r["state"] in ("touch", "penetration")]
        issues = []
        if hits:
            issues.append("名义凸体在轨迹内发生接触或穿透")
        if pending:
            issues.append("存在未决区间，请退回实体复查")
        return outcome(
            issues,
            uncertain=bool(pending),
            operation=26,
            method="convex-linear-sat-v1",
            source_sha256=digest(data),
            axes=total,
            used=used,
            segments=rows,
            unresolved=pending,
            hit_count=len(hits),
            signed_off=False,
        )

    scale = lcm(10**9, *(x.as_integer_ratio()[1] for x in values))
    if scale.bit_length() > 192:
        unsafe = "coordinate_precision"

    def scaled(x):
        i, d = x.as_integer_ratio()
        return i * (scale // d)

    def point(p):
        return tuple(map(scaled, p))

    pad = scaled(clearance) + scaled(uncertainty)
    axes = None
    if not unsafe:
        points = [[point(p) for p in b["points_mm"]] for b in meshes]
        solids = [
            _solid(p, m["triangles"]) for p, m in zip(points, meshes, strict=True)
        ]
        if None in solids:
            unsafe = "nonconvex"
        else:
            axes = _axes(points, solids, pad)
            if axes is None:
                unsafe = "projection_budget"
    rows = []
    used = 0
    count = len(axes or ())
    charge = count * (2 if pad else 1)
    for (left, a, r), (right, b, s) in pairwise(keys):
        row = {"segment": [left, right]}
        rows.append(row)
        if unsafe or r or s or used + charge > budget:
            row.update(
                state="unresolved",
                reason=unsafe or ("rotation" if r or s else "axis_budget"),
            )
            continue
        used += charge
        start = sub(point(a[0]), point(a[1]))
        finish = sub(point(b[0]), point(b[1]))
        direct = _window(axes, start, finish)
        if direct:
            row.update(
                state="touch" if direct[2] else "penetration",
                **_interval(direct, left, right),
            )
            if direct[3] is not None:
                axis = direct[3]
                delta = dot(start, axis) + direct[0] * dot(sub(finish, start), axis)
                p, q = ([dot(v, axis) for v in body] for body in points)
                a_limit, b_limit = (
                    (max(p), min(q)) if max(p) + delta == min(q) else (min(p), max(q))
                )
                row["support_vertices"] = {
                    name: [i for i, c in enumerate(values_on_axis) if c == limit]
                    for name, values_on_axis, limit in (
                        (ids[0], p, a_limit),
                        (ids[1], q, b_limit),
                    )
                }
        elif pad and (possible := _window(axes, start, finish, padded=True)):
            row.update(
                state="unresolved",
                reason="clearance_or_uncertainty",
                **_interval(possible, left, right),
            )
        else:
            row.update(state="separated")
    return summary(rows, used, count)
