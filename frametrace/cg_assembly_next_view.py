"""CPU preview helpers for nominal box assemblies. No display-latency claims."""

import math
from itertools import product
from time import perf_counter

from .cg_assembly_next import Scene, cross, dot, fixture, merged, minus, mul, plus, unit
from .cg_assembly_next_check import support
from .industrial_review.common import integer, need, number, vector


def ray_box(org, direction, bounds):
    lo, hi = 0, math.inf
    for k in range(3):
        v = direction[k]
        if abs(v) < 1e-14:
            if not bounds[k] <= org[k] <= bounds[k + 3]:
                return None
        else:
            a, b = sorted(((bounds[k] - org[k]) / v, (bounds[k + 3] - org[k]) / v))
            lo, hi = max(lo, a), min(hi, b)
            if lo > hi:
                return None
    return lo, hi


def hit(body, origin, direction):
    direction = unit(vector(list(direction)))
    delta = minus(vector(list(origin)), body.center)
    return ray_box(
        tuple(dot(delta, a) for a in body.axes),
        tuple(dot(direction, a) for a in body.axes),
        mul(body.half, -1) + body.half,
    )


def tree(objects):
    bounds = merged(b.bounds for b in objects)
    if len(objects) <= 6:
        return bounds, objects, None
    axis = max(range(3), key=lambda k: bounds[k + 3] - bounds[k])
    ordered = sorted(objects, key=lambda b: b.center[axis])
    mid = len(ordered) // 2
    return bounds, None, (tree(ordered[:mid]), tree(ordered[mid:]))


def visible(scene, isolate=None, hidden=()):
    names = set(scene.branch(isolate or scene.order[0]))
    for name in hidden:
        names.difference_update(scene.branch(name))
    return sorted(names & scene.bodies.keys())


class Picker:
    def __init__(self, scene):
        self.scene = scene
        self.tree = tree(tuple(scene.bodies.values()))

    def query(self, origin, direction, include=None, limit=64):
        integer(limit, 1, 20000)
        org = vector(list(origin))
        u = unit(vector(list(direction)))
        todo = [self.tree]
        contacts = []
        tested = 0
        while todo:
            bounds, leaf, branches = todo.pop()
            if ray_box(org, u, bounds) is None:
                continue
            if branches:
                todo.extend(branches)
                continue
            for body in leaf:
                if include is not None and body.id not in include:
                    continue
                tested += 1
                interval = hit(body, org, u)
                if interval is not None:
                    contacts.append((interval[0], body.id, interval[1]))
        contacts.sort()
        ambiguous = len(contacts) > 1 and abs(contacts[0][0] - contacts[1][0]) <= 1e-8
        return {
            "hits": [
                {"id": i, "enter": a, "exit": b, "xyz": plus(org, mul(u, a))}
                for a, i, b in contacts[:limit]
            ],
            "ambiguous": ambiguous,
            "truncated": len(contacts) > limit,
            "tested": tested,
        }


def window(scene, lower, upper):
    a, b = map(vector, (lower, upper))
    need(all(a[k] < b[k] for k in range(3)), "视区无效")
    return sorted(
        k
        for k, p in scene.bodies.items()
        if all(a[j] <= p.bounds[j + 3] and p.bounds[j] <= b[j] for j in range(3))
    )


def explode(scene, group, spacing):
    number(spacing, 0, 1e5)
    bounds = scene.bounds[group]
    center = mul(plus(bounds[:3], bounds[3:]), 0.5)
    out = {}
    for child in scene.children[group]:
        box = scene.bounds[child]
        direction = minus(mul(plus(box[:3], box[3:]), 0.5), center)
        need(math.hypot(*direction) > 1e-9, "同心件需指定拆卸方向")
        offset = mul(unit(direction), spacing)
        for name in scene.branch(child):
            if name in scene.bodies:
                out[name] = plus(scene.bodies[name].center, offset)
    return out


def lod(body, distance, focal_px, last="proxy", pinned=False):
    """Switch with hysteresis; preserve selected parts even when distant."""
    number(distance, 0, 1e9)
    number(focal_px, 0.01, 1e6)
    need(last in ("full", "proxy", "hidden"), "未知细节等级")
    r = math.hypot(*body.half)
    if pinned or distance <= r:
        return "full"
    span = 2 * r * focal_px / math.sqrt(distance**2 - r**2)
    if span >= (36 if last == "full" else 48):
        return "full"
    return "hidden" if span < (4 if last == "hidden" else 2) else "proxy"


def section(body, normal, offset):
    """Plane n·p=offset. Return a convex, ordered perimeter, not an AABB cut."""
    n = unit(vector(normal))
    number(offset)
    if abs(dot(body.center, n) - offset) > support(body, n) + 1e-8:
        return []
    corners = {}
    for signs in product((-1, 1), repeat=3):
        v = body.center
        for axis, sign, r in zip(body.axes, signs, body.half, strict=True):
            v = plus(v, mul(axis, sign * r))
        corners[signs] = v
    points = []
    for signs, p in corners.items():
        d = dot(p, n) - offset
        if abs(d) <= 1e-8:
            points.append(p)
        for j, s in enumerate(signs):
            if s == 1:
                continue
            q = corners[signs[:j] + (1,) + signs[j + 1 :]]
            f = dot(q, n) - offset
            if min(d, f) < -1e-8 and max(d, f) > 1e-8:
                points.append(plus(p, mul(minus(q, p), d / (d - f))))
    need(len(points) >= 3, "平面只接触棱或顶点")
    c = tuple(sum(a) / len(a) for a in zip(*points, strict=True))
    x = unit(cross(n, (1, 0, 0) if abs(n[0]) < 0.8 else (0, 1, 0)))
    y = cross(n, x)
    return sorted(
        points, key=lambda p: math.atan2(dot(minus(p, c), y), dot(minus(p, c), x))
    )


class Camera:
    def __init__(self, eye, target, up, px_per_mm):
        self.eye = vector(list(eye))
        self.z = unit(minus(vector(list(target)), self.eye))
        self.x = unit(cross(self.z, vector(list(up))))
        self.y = cross(self.z, self.x)
        self.scale = number(px_per_mm, 1e-6, 1e6)

    def project(self, p):
        d = minus(p, self.eye)
        need(dot(d, self.z) > 0, "点在镜后")
        return dot(self.x, d) * self.scale, dot(self.y, d) * self.scale

    def ray(self, x, y):
        return plus(
            self.eye, plus(mul(self.x, x / self.scale), mul(self.y, y / self.scale))
        ), self.z


def benchmark(cols=72, rows=56, mixed=False):
    data = fixture(cols, rows, mixed)
    t = perf_counter()
    scene = Scene(data)
    picker = Picker(scene)
    build = perf_counter() - t
    delays = []
    failed = []
    tested = 0
    target = (20 * (cols - 1), 20 * (rows - 1), 0)
    # Expected centres from fixture construction, independent of Scene.matrices.
    for i in range(rows * cols):
        start = perf_counter()
        angle = math.tau * (i % 120) / 120
        eye = plus(target, (450 * math.cos(angle), 450 * math.sin(angle), 3500))
        camera = Camera(eye, target, [0, 1, 0], 1.8)
        xyz = (40 * (i % cols), 40 * (i // cols), 0)
        px = camera.project(xyz)
        result = picker.query(*camera.ray(*px), limit=1)
        delays.append((perf_counter() - start) * 1000)
        tested += result["tested"]
        if (
            not result["hits"]
            or result["hits"][0]["id"] != f"piece{i}"
            or result["ambiguous"]
        ):
            failed.append(i)
    return {
        "mixed": mixed,
        "parts": len(scene.parts),
        "instances": len(delays),
        "triangles_equivalent": 12 * len(delays),
        "accuracy": 1 - len(failed) / len(delays),
        "misses": failed,
        "p95_ms": sorted(delays)[math.ceil(len(delays) * 0.95) - 1],
        "max_ms": max(delays),
        "build_s": build,
        "mean_candidates": tested / len(delays),
        "display_latency_ms": None,
        "signed_off": False,
    }
