"""Closed-set triangle contacts beyond shared mesh simplices, on the decoded dyadic grid."""

from operator import itemgetter


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _normal(tri):
    a, b, c = tri
    return cross(sub(b, a), sub(c, a))


def _segment(p, q, tri, n):
    a, b, c = tri
    dp, dq = dot(n, sub(p, a)), dot(n, sub(q, a))
    if dp * dq > 0:
        return False
    if dp == dq == 0:
        # In-plane separating axes include the normal to the segment itself.
        for side in (sub(b, a), sub(c, b), sub(a, c), sub(q, p)):
            axis = cross(n, side)
            lo, hi = sorted((dot(axis, p), dot(axis, q)))
            coords = (dot(axis, a), dot(axis, b), dot(axis, c))
            if max(coords) < lo or min(coords) > hi:
                return False
        return True
    direction = sub(q, p)
    u, v, w = sub(a, p), sub(b, p), sub(c, p)
    sides = (
        dot(direction, cross(u, v)),
        dot(direction, cross(v, w)),
        dot(direction, cross(w, u)),
    )
    return min(sides) >= 0 or max(sides) <= 0


def _contact(first, second, pts, n, m):
    common = set(first) & set(second)
    if len(common) == 2:
        i, j = common
        p, q = pts[i], pts[j]
        a, b = (
            pts[next(k for k in face if k not in common)] for face in (first, second)
        )
        # Non-coplanar adjacent triangles intersect exactly in their common edge.
        if dot(n, sub(b, p)):
            return False
        base = sub(q, p)
        return dot(cross(base, sub(a, p)), cross(base, sub(b, p))) > 0
    if len(common) == 3:
        return True
    for source, target, norm in ((first, second, m), (second, first, n)):
        tri = tuple(pts[k] for k in target)
        for i in range(3):
            u, v = source[i - 1], source[i]
            # If two triangles meet beyond a shared vertex, some opposite edge
            # meets the other closed triangle, including containment in its plane.
            if (
                u not in common
                and v not in common
                and _segment(pts[u], pts[v], tri, norm)
            ):
                return True
    return False


def _bbox(points):
    return tuple((min(axis), max(axis)) for axis in zip(*points, strict=True))


def _disjoint(a, b):
    return any(hi < lo2 or hi2 < lo for (lo, hi), (lo2, hi2) in zip(a, b, strict=True))


def _tree(boxes, ids):
    lowhigh = tuple(
        (min(boxes[i][axis][0] for i in ids), max(boxes[i][axis][1] for i in ids))
        for axis in range(3)
    )
    if len(ids) <= 8:
        return lowhigh, ids, None
    axis = max(range(3), key=lambda k: lowhigh[k][1] - lowhigh[k][0])
    ids.sort(key=lambda i: sum(boxes[i][axis]))
    mid = len(ids) // 2
    return lowhigh, None, (_tree(boxes, ids[:mid]), _tree(boxes, ids[mid:]))


def examine(points, faces, *, max_pairs=200_000, max_nodes=2_000_000):
    """Call after the indexed manifold check. Incomplete scans must stop automatic repair."""
    report = {
        "complete": False,
        "candidates": 0,
        "contacts": 0,
        "examples": [],
        "reason": None,
    }
    # All integer ratios of finite Python floats have power-of-two denominators.
    # Exact integer orientation tests avoid an arbitrary welding tolerance in mm.
    ratios = [[x.as_integer_ratio() for x in p] for p in points]
    scale = max(d for row in ratios for _, d in row)
    if scale.bit_length() > 192:
        return report | {"reason": "坐标精度范围超限"}
    pts = [tuple(i * (scale // d) for i, d in row) for row in ratios]
    triangles = [itemgetter(*face)(pts) for face in faces]
    normals = [_normal(tri) for tri in triangles]
    if any(not any(n) for n in normals):
        return report | {"reason": "精确坐标下存在退化面"}
    boxes = [_bbox(tri) for tri in triangles]
    tree = _tree(boxes, list(range(len(faces))))
    visited = 0
    for i, box in enumerate(boxes):
        todo = [tree]
        while todo:
            bounds, ids, branches = todo.pop()
            visited += 1
            if visited > max_nodes:
                return report | {"reason": "空间索引检查超限"}
            if _disjoint(box, bounds):
                continue
            if branches:
                todo.extend(branches)
                continue
            for j in ids:
                if j <= i or _disjoint(box, boxes[j]):
                    continue
                if report["candidates"] >= max_pairs:
                    return report | {"reason": "面片相交检查超限"}
                report["candidates"] += 1
                if _contact(faces[i], faces[j], pts, normals[i], normals[j]):
                    report["contacts"] += 1
                    if len(report["examples"]) < 12:
                        report["examples"].append([i, j])
    return report | {"complete": True}
