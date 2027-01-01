"""Index-preserving repair of one orientable triangle shell, in millimetres.
Geometry is never sewn, remeshed or filled. The genus counts handles, not CAD features.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict

from .self_contact import examine


def _sub(a, b):
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def _cross(u, v):
    x, y, z = u
    i, j, k = v
    return y * k - z * j, z * i - x * k, x * j - y * i


def _dot(u, v):
    return math.fsum(a * b for a, b in zip(u, v))


def _hash(pts, faces):
    return hashlib.sha256(
        json.dumps([pts, [sorted(t) for t in faces]], separators=(",", ":")).encode()
    ).hexdigest()


def _read(mesh):
    if type(mesh) is not dict or set(mesh) != {"points_mm", "triangles"}:
        raise ValueError("只接收 points_mm 和 triangles 两项")
    pts, faces = mesh["points_mm"], mesh["triangles"]
    if (
        type(pts) is not list
        or not 3 <= len(pts) <= 10000
        or type(faces) is not list
        or not 1 <= len(faces) <= 20000
    ):
        raise ValueError("请输入 3–10000 个顶点和 1–20000 个三角面")
    for p in pts:
        if (
            type(p) is not list
            or len(p) != 3
            or not all(
                type(x) in (float, int) and -1e9 <= x <= 1e9 and math.isfinite(x)
                for x in p
            )
        ):
            raise ValueError("顶点需为三个有效毫米坐标，绝对值不得超过 10⁹")
    for f in faces:
        if (
            type(f) is not list
            or len(f) != 3
            or not all(type(i) is int and 0 <= i < len(pts) for i in f)
        ):
            raise ValueError("三角面需含三个从 0 开始的有效顶点索引")
    return pts, faces


def _disconnected(ring):
    todo = [next(iter(ring))]
    seen = set()
    while todo:
        v = todo.pop()
        if v not in seen:
            seen.add(v)
            todo.extend(ring[v] - seen)
    return len(seen) != len(ring)


def _inspect(pts, faces):
    edges = defaultdict(list)
    rings = defaultdict(lambda: defaultdict(set))
    seen = set()
    repeated, flat = [], []
    for i, face in enumerate(faces):
        a, b, c = face
        key = tuple(sorted(face))
        if key in seen:
            repeated.append(i)
        seen.add(key)
        if len(set(face)) != 3 or not math.hypot(
            *_cross(_sub(pts[b], pts[a]), _sub(pts[c], pts[a]))
        ):
            flat.append(i)
        for u, v, w in ((a, b, c), (b, c, a), (c, a, b)):
            edges[min(u, v), max(u, v)].append((i, u < v))
            rings[u][v].add(w)
            rings[u][w].add(v)
    isolated = sorted(set(range(len(pts))) - rings.keys())
    split = [i for i, ring in rings.items() if _disconnected(ring)]
    open_edges, multi = [], []
    adjacency = defaultdict(list)
    conflicts = 0
    for edge, pairs in edges.items():
        if len(pairs) == 1:
            open_edges.append(edge)
        elif len(pairs) > 2:
            multi.append(edge)
        # A fan suffices for connectivity. Only pairs propagate winding constraints.
        first, sign = pairs[0]
        for other, side in pairs[1:]:
            parity = sign == side
            adjacency[first].append((other, parity))
            adjacency[other].append((first, parity))
            if len(pairs) == 2:
                conflicts += int(parity)
    sizes = []
    flips = {}
    possible = True
    for start in range(len(faces)):
        if start in flips:
            continue
        before = len(flips)
        flips[start] = False
        stack = [start]
        while stack:
            i = stack.pop()
            for j, parity in adjacency[i]:
                wanted = flips[i] ^ parity
                if j not in flips:
                    flips[j] = wanted
                    stack.append(j)
                elif flips[j] != wanted:
                    possible = False
        sizes.append(len(flips) - before)
    details = {
        "vertices": len(pts),
        "edges": len(edges),
        "faces": len(faces),
        "shells": len(sizes),
        "faces_per_shell": sizes,
        "through_holes": None,
        "conflicting_edges": conflicts,
        "examples": {},
    }
    reasons = []
    for name, items, description in (
        ("duplicate_faces", repeated, "重面"),
        ("degenerate_faces", flat, "退化三角面"),
        ("isolated_vertices", isolated, "孤立顶点"),
        ("split_vertices", split, "顶点邻域存在多个独立扇区"),
        ("boundary_edges", open_edges, "开边"),
        ("nonmanifold_edges", multi, "非流形边"),
    ):
        details[name] = len(items)
        if items:
            details["examples"][name] = items[:12]
            reasons.append(f"{description} {len(items)} 处")
    if len(sizes) != 1:
        reasons.append("多壳或嵌套壳需工程师辨识")
    if not possible and not multi:
        reasons.append("面不可定向")
    if not reasons:
        chi = len(pts) - len(edges) + len(faces)
        if chi > 2 or chi % 2:
            reasons.append("欧拉示性数异常")
        else:
            details.update(euler=chi, through_holes=(2 - chi) // 2)
    return details, flips, reasons


def _volume(relative, faces):
    return (
        math.fsum(
            _dot(relative[a], _cross(relative[b], relative[c])) for a, b, c in faces
        )
        / 6
    )


def review(mesh):
    """Return a read-only discrepancy report or a separate index correction."""
    pts, faces = _read(mesh)
    topology, flips, reasons = _inspect(pts, faces)
    result = {
        "state": "blocked",
        "topology": topology,
        "issues": reasons,
        "invariant_sha256": _hash(pts, faces),
        "conflicting_edges_before": topology["conflicting_edges"],
        "self_intersection_checked": False,
        "manufacturing_approved": False,
    }
    if reasons:
        return result
    scan = examine(pts, faces)
    result["self_intersection_checked"] = scan["complete"]
    result["self_contact"] = scan
    if scan["contacts"]:
        reasons.append(
            f"发现越过共享顶点或边的接触或自相交，至少 {scan['contacts']} 对面"
        )
    if not scan["complete"]:
        reasons.append(scan["reason"] + "，未完成自相交检查")
    if reasons:
        return result
    # Rebase first so large site coordinates do not pollute local signed volumes.
    rel = [_sub(p, pts[0]) for p in pts]
    result["raw_signed_sum_mm3"] = _volume(rel, faces)
    unified = [
        (a, c, b) if flips[i] else (a, b, c) for i, (a, b, c) in enumerate(faces)
    ]
    vol = _volume(rel, unified)
    extent = max(abs(x) for p in rel for x in p)
    if abs(vol) <= extent**3 * 1e-14:
        reasons.append("体积过小或退化")
        return result
    changed = [i for i in range(len(faces)) if flips[i] != (vol < 0)]
    fixed = [list(f) for f in faces]
    for i in changed:
        fixed[i][1], fixed[i][2] = fixed[i][2], fixed[i][1]
    after, _, issues = _inspect(pts, fixed)
    measured = _volume(rel, fixed)
    checksum = _hash(pts, fixed)
    if (
        issues
        or after["conflicting_edges"]
        or checksum != result["invariant_sha256"]
        or topology["through_holes"] != after["through_holes"]
        or measured <= 0
        or not math.isclose(abs(vol), measured, rel_tol=1e-12)
    ):
        raise ValueError("纠向后复核不一致，已拒绝生成修订")
    return dict(
        result,
        state="review",
        triangles=fixed,
        reversed=changed,
        algebraic_mm3=measured,
        consistent_volume_mm3=abs(vol),
        after=after,
        repaired_invariant_sha256=checksum,
    )


def _cast(origin, direction, triangles, source, eps):
    """Nearest positive ray intersection. Only an outward exit can support a wall estimate."""
    best = math.inf
    hit = None
    for j, (point, u, v, norm, area) in enumerate(triangles):
        if j == source:
            continue
        det = -_dot(direction, norm)
        if abs(det) < area * 1e-11:
            continue
        t = _sub(origin, point)
        s = _dot(t, _cross(direction, v)) / det
        if not -1e-10 <= s <= 1 + 1e-10:
            continue
        q = _cross(t, u)
        r = _dot(direction, q) / det
        if r < -1e-10 or r + s > 1 + 1e-10:
            continue
        distance = _dot(v, q) / det
        if eps < distance < best:
            best = distance
            hit = j if det < 0 else None
    return (best, hit) if hit is not None else None


def sample_walls(points, faces, limit_mm):
    """Bounded inward face-centroid ray sampling. No manufacturing clearance is issued."""
    rel = [_sub(p, points[0]) for p in points]
    eps = max(abs(x) for p in rel for x in p) * 1e-13
    triangles = []
    for a, b, c in faces:
        u, v = _sub(rel[b], rel[a]), _sub(rel[c], rel[a])
        normal = _cross(u, v)
        triangles.append((rel[a], u, v, normal, math.hypot(*normal)))
    size = len(faces)
    count = min(size, 256, 500000 // size)
    distances = []
    for k in range(count):
        i = k * size // count
        point, u, v, normal, area = triangles[i]
        origin = tuple(x + (y + z) / 3 for x, y, z in zip(point, u, v))
        hit = _cast(origin, tuple(-x / area for x in normal), triangles, i, eps)
        if hit:
            distance, j = hit
            distances.append({"source": i, "exit": j, "distance_mm": distance})
    shortest = min(distances, key=lambda r: r["distance_mm"], default=None)
    return {
        "limit_mm": limit_mm,
        "samples": count,
        "hits": len(distances),
        "shortest": shortest,
        "below_limit": sum(r["distance_mm"] < limit_mm for r in distances),
        "readings": distances,
        "minimum_certified": False,
    }
