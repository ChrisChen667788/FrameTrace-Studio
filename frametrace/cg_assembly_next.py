"""Revision-aware nominal box assemblies. Local units convert once to mm; mass is in kg."""

import csv
import io
import math
from collections import Counter, defaultdict
from copy import deepcopy
from dataclasses import dataclass

from .geometry_next.datum_review import world_points
from .industrial_review.common import digest, fields, ident, items, need, number, vector

UNIT = {"mm": 1, "cm": 10, "m": 1000, "in": 25.4}
AXES = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
COLUMNS = ["id", "parent", "part", "x_mm", "y_mm", "z_mm", "rx_deg", "ry_deg", "rz_deg"]
ORIGIN = (0, 0, 0)


def plus(a, b):
    return tuple(u + v for u, v in zip(a, b, strict=True))


def minus(a, b):
    return tuple(u - v for u, v in zip(a, b, strict=True))


def mul(v, q):
    return tuple(x * q for x in v)


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def cross(a, b):
    return tuple(a[k - 2] * b[k - 1] - a[k - 1] * b[k - 2] for k in range(3))


def unit(v):
    n = math.hypot(*v)
    need(n > 1e-12, "方向向量退化")
    return mul(v, 1 / n)


def pose(offset=ORIGIN, angles=ORIGIN):
    """Rz Ry Rx applied to column vectors."""
    offset = vector(list(offset))
    x, y, z = (math.radians(number(a, -36000, 36000)) for a in angles)
    sa, sb, sc = map(math.sin, (x, y, z))
    ca, cb, cc = map(math.cos, (x, y, z))
    return [
        [cc * cb, cc * sb * sa - sc * ca, cc * sb * ca + sc * sa, offset[0]],
        [sc * cb, sc * sb * sa + cc * ca, sc * sb * ca - cc * sa, offset[1]],
        [-sb, cb * sa, cb * ca, offset[2]],
        [0, 0, 0, 1],
    ]


def compose(a, b):
    return [[dot(row, col) for col in zip(*b, strict=True)] for row in a]


def point(m, p=ORIGIN):
    return tuple(dot(row, (*p, 1)) for row in m[:3])


def inverse(m):
    t = point(m)
    return [[*r, -dot(r, t)] for r in tuple(zip(*m[:3], strict=True))[:3]] + [
        [0, 0, 0, 1]
    ]


def parse_bom(raw):
    need(type(raw) is bytes and 0 < len(raw) <= 8 * 1024**2, "BOM 过大或为空")
    rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    need(next(rows, None) == COLUMNS, "BOM 列名或顺序不符")
    result = []
    for row in rows:
        need(len(row) == 9 and len(result) < 20000, "BOM 列数或行数异常")
        values = [number(float(x)) for x in row[3:]]
        result.append(
            {
                "id": ident(row[0]),
                "parent": ident(row[1]) if row[1] else None,
                "part": ident(row[2]) if row[2] else None,
                "local": pose(values[:3], values[3:]),
            }
        )
    return items(result, 20000)


def catalog(parts):
    out = {}
    for p in items(parts, 20000):
        fields(p, "id drawing revision material unit size mass_kg")
        name = ident(p["id"])
        need(name not in out and p["unit"] in UNIT, "零件代号重复或单位不支持")
        for key in ("drawing", "revision", "material"):
            ident(p[key])
        size = tuple(number(v, 1e-8, 1e7) * UNIT[p["unit"]] for v in vector(p["size"]))
        number(p["mass_kg"], 1e-9, 1e8)
        out[name] = {**p, "mm": size}
    return out


def hierarchy(rows, parts):
    nodes = {}
    children = defaultdict(list)
    for r in items(rows, 20000):
        fields(r, "id parent part local")
        name = ident(r["id"])
        need(name not in nodes, "实例号重复")
        parent = r["parent"]
        if parent is not None:
            ident(parent)
        need(r["part"] is None or ident(r["part"]) in parts, "零件清单未定义")
        world_points([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], r["local"])
        nodes[name] = r
        children[parent].append(name)
    need(len(children[None]) == 1, "总装根必须唯一")
    order = children[None][:]
    depth = {order[0]: 0}
    for name in order:
        need(depth[name] < 64, "层级过深")
        need(
            bool(children[name]) == (nodes[name]["part"] is None),
            "装配组必须有子项，零件必须为叶节点",
        )
        for child in sorted(children[name]):
            order.append(child)
            depth[child] = depth[name] + 1
    need(len(order) == len(nodes), "BOM 循环或父件不存在")
    return nodes, dict(children), order


def merged(boxes):
    seq = tuple(boxes)
    need(seq, "无可见实体")
    return tuple((min if k < 3 else max)(a[k] for a in seq) for k in range(6))


@dataclass(frozen=True)
class Body:
    id: str
    center: tuple
    axes: tuple
    half: tuple
    bounds: tuple
    mass: float


def body(name, matrix, part):
    axes = tuple(zip(*(r[:3] for r in matrix[:3]), strict=True))
    half = mul(part["mm"], 0.5)
    center = point(matrix)
    ext = [
        sum(abs(a[k]) * v for a, v in zip(axes, half, strict=True)) for k in range(3)
    ]
    return Body(
        name,
        center,
        axes,
        half,
        minus(center, ext) + plus(center, ext),
        part["mass_kg"],
    )


class Scene:
    """Snapshot. Only reuse previously built immutable bodies with matching dependency keys."""

    def __init__(self, data, previous=None):
        fields(data, "assembly revision parts nodes")
        self.name = ident(data["assembly"])
        self.revision = ident(data["revision"])
        self.data = deepcopy(data)
        self.parts = catalog(self.data["parts"])
        self.nodes, self.children, self.order = hierarchy(
            self.data["nodes"], self.parts
        )
        self.pin = digest(self.data)
        self.matrices = {}
        self.bodies = {}
        self.bounds = {}
        self.keys = {}
        self.reused = set()
        for name in self.order:
            n = self.nodes[name]
            parent = n["parent"]
            part = self.parts.get(n["part"])
            self.keys[name] = digest([self.name, self.keys.get(parent), n, part])
            if previous is not None and previous.keys.get(name) == self.keys[name]:
                m = deepcopy(previous.matrices[name])
                self.reused.add(name)
                if part:
                    self.bodies[name] = previous.bodies[name]
            else:
                m = (
                    compose(self.matrices[parent], n["local"])
                    if parent
                    else deepcopy(n["local"])
                )
                if part:
                    self.bodies[name] = body(name, m, part)
            self.matrices[name] = m
        for name in reversed(self.order):
            self.bounds[name] = (
                self.bodies[name].bounds
                if name in self.bodies
                else merged(self.bounds[k] for k in self.children[name])
            )

    def branch(self, name):
        need(name in self.nodes, "未知装配节点")
        group = [name]
        for k in group:
            group.extend(self.children[k])
        return group

    def relative(self, source, target, xyz):
        return point(
            inverse(self.matrices[target]), point(self.matrices[source], vector(xyz))
        )

    def bom(self, name):
        counts = Counter(
            self.nodes[k]["part"] for k in self.branch(name) if k in self.bodies
        )
        return [
            {
                "part": k,
                "quantity": counts[k],
                "mass_kg": counts[k] * self.parts[k]["mass_kg"],
            }
            for k in sorted(counts)
        ]

    def mass(self, name):
        parts = [self.bodies[k] for k in self.branch(name) if k in self.bodies]
        mass = math.fsum(b.mass for b in parts)
        center = [
            math.fsum(b.center[k] * b.mass for b in parts) / mass for k in range(3)
        ]
        return mass, center

    def inertia(self, name):
        """Centroidal inertia tensor in kg mm², homogeneous box approximation."""
        _, center = self.mass(name)
        rows = [[0.0] * 3 for _ in range(3)]
        for k in self.branch(name):
            if k not in self.bodies:
                continue
            b = self.bodies[k]
            d = minus(b.center, center)
            trace = dot(d, d) + dot(b.half, b.half) / 3
            for i in range(3):
                for j in range(3):
                    moment = sum(
                        a[i] * a[j] * h * h / 3
                        for a, h in zip(b.axes, b.half, strict=True)
                    )
                    rows[i][j] += b.mass * (trace * (i == j) - d[i] * d[j] - moment)
        return rows

    def conflicts(self):
        revisions = defaultdict(set)
        for k in self.bodies:
            p = self.parts[self.nodes[k]["part"]]
            revisions[p["drawing"]].add(p["revision"])
        return {k: sorted(v) for k, v in revisions.items() if len(v) > 1}


def fixture(cols=6, rows=4, mixed=False):
    need(
        type(cols) is int
        and type(rows) is int
        and 1 <= cols <= 128
        and 1 <= rows <= 128
        and type(mixed) is bool,
        "样件参数无效",
    )
    parts = []
    nodes = [{"id": "root", "parent": None, "part": None, "local": pose()}]
    for i in range(rows):
        group = f"rack{i}"
        nodes.append(
            {"id": group, "parent": "root", "part": None, "local": pose([0, i * 40, 0])}
        )
        for j in range(cols):
            n = i * cols + j
            key = f"p{n if mixed else 0}"
            if not n or mixed:
                parts.append(
                    {
                        "id": key,
                        "drawing": f"D{n}",
                        "revision": "R1",
                        "material": "steel",
                        "unit": "mm",
                        "size": [16 + (n % 7), 14 + (n % 5), 8 + (n / 2000)],
                        "mass_kg": 0.1 + n * 0.001,
                    }
                )
            nodes.append(
                {
                    "id": f"piece{n}",
                    "parent": group,
                    "part": key,
                    "local": pose([40 * j, 0, 0], [0, 0, n * 7 % 90 if mixed else 0]),
                }
            )
    return {"assembly": "rack", "revision": "R1", "parts": parts, "nodes": nodes}
