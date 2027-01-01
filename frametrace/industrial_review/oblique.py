"""Compare closed oblique teaching sections against true OCCT elliptical intersections."""

import math
from collections import defaultdict
from itertools import pairwise

from .. import cad
from ..geometry_next.winding import review
from .common import digest, fields, need, outcome, unit, vector
from .sections import _cad, _error, _validate


def _loops(points, faces, n, offset):
    d = [sum(a * b for a, b in zip(p, n, strict=True)) - offset for p in points]
    need(min(map(abs, d)) > 1e-8, "切面经过网格顶点，请调整平面")
    neighbors = defaultdict(list)
    positions = {}
    for a, b, c in faces:
        edges = []
        for u, v in ((a, b), (b, c), (c, a)):
            if (d[u] > 0) == (d[v] > 0):
                continue
            key = (u, v) if u < v else (v, u)
            if key not in positions:
                t = d[u] / (d[u] - d[v])
                positions[key] = [
                    s + (e - s) * t for s, e in zip(points[u], points[v], strict=True)
                ]
            edges.append(key)
        if edges:
            i, j = edges
            neighbors[i].append(j)
            neighbors[j].append(i)
    need(
        positions and all(len(row) == 2 for row in neighbors.values()),
        "截面为空或存在开环",
    )
    remaining = set(positions)
    loops = []
    for start in sorted(positions):
        if start not in remaining:
            continue
        key = start
        previous = None
        path = []
        while key in remaining:
            remaining.remove(key)
            path.append(positions[key])
            a, b = neighbors[key]
            previous, key = key, b if a == previous else a
        need(start == key and len(path) >= 3, "交环拓扑异常")
        path.append(path[0])
        loops.append(
            {
                "points_mm": path,
                "perimeter_mm": math.fsum(math.dist(a, b) for a, b in pairwise(path)),
            }
        )
    need(len(loops) <= 24, "截面复杂度超限")
    return loops


def _ellipses(shape, n, z, expected):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Ellipse
    from OCP.gp import gp_Pln
    from OCP.TopAbs import TopAbs_EDGE

    from .. import cad_kernel as k

    with cad._LOCK:
        plane = gp_Pln(k.gp_Pnt(0, 0, z), k.gp_Dir(*n))
        operation = BRepAlgoAPI_Section(shape, plane)
        need(operation.IsDone(), "斜切求交失败")
        it = k.TopExp_Explorer(operation.Shape(), TopAbs_EDGE)
        rings = []
        while it.More():
            edge = k.TopoDS.Edge(it.Current())
            curve = BRepAdaptor_Curve(edge)
            need(curve.IsClosed(), "存在裁断交环，需单独核验")
            if curve.GetType() == GeomAbs_Ellipse:
                ellipse = curve.Ellipse()
                major, minor = ellipse.MajorRadius(), ellipse.MinorRadius()
                center = ellipse.Location().Coord()
            elif curve.GetType() == GeomAbs_Circle:
                circle = curve.Circle()
                major = minor = circle.Radius()
                center = circle.Location().Coord()
            else:
                raise ValueError("截面不是整圆或完整椭圆")
            props = k.GProp_GProps()
            k.BRepGProp.LinearProperties_s(edge, props)
            rings.append(
                {
                    "center_mm": list(center),
                    "major_mm": major,
                    "minor_mm": minor,
                    "perimeter_mm": props.Mass(),
                    "area_mm2": math.pi * major * minor,
                }
            )
            it.Next()
    need(len(rings) == len(expected), "CAD 交环数量异常")
    free = list(expected)
    for ring in rings:
        cx, cy, cz = ring["center_mm"]
        candidates = [
            row
            for row in free
            if math.hypot(row[0] - cx, row[1] - cy) < 1e-6
            and abs(row[2] - ring["minor_mm"]) < 1e-6
        ]
        need(
            len(candidates) == 1
            and abs(ring["major_mm"] * n[2] - ring["minor_mm"]) < 1e-6
            and abs(cx * n[0] + cy * n[1] + (cz - z) * n[2]) < 1e-6,
            "CAD 椭圆不符合图纸",
        )
        entry = candidates[0]
        free.remove(entry)
        ring.update(kind=entry[3], id=entry[4])
    return sorted(rings, key=lambda r: r["id"])


class SectionProbe:
    """Pay the full indexed-shell review once, never cache untrusted mutable inputs."""

    def __init__(self, design):
        from .. import cad_kernel as k

        r, h, z, tol, guard, wall = _validate(design)
        self.part = design["part"]
        self.r, self.h, self.z, self.tol, self.guard, self.wall = (
            r,
            h,
            z,
            tol,
            guard,
            wall,
        )
        holes = design["holes"]
        mesh = design["teaching_mesh"]
        self.provided = mesh is not None
        if mesh is None:
            mesh, _ = _cad(r, h, holes, z, None)
        audit = review(mesh)
        need(audit["state"] == "review", "网格未通过闭壳检查")
        self.mesh_sha = digest(mesh)
        self.design_sha = digest(design)
        self.points = tuple(tuple(p) for p in mesh["points_mm"])
        self.faces = tuple(tuple(f) for f in audit["triangles"])
        self.expected = [(0, 0, r, "cut", 0)]
        with cad._LOCK:
            shape = k._cyl(0, 0, 0, r, h)
            for i, hole in enumerate(holes, 1):
                x, y, radius = hole["x"], hole["y"], hole["radius_mm"]
                self.expected.append((x, y, radius, "hole", i))
                op = k.BRepAlgoAPI_Cut(shape, k._cyl(x, y, -1, radius, h + 2))
                need(op.IsDone(), "CAD 通孔未完成")
                shape = op.Shape()
            need(k.BRepCheck_Analyzer(shape).IsValid(), "CAD 实体无效")
            self._shape = shape

    def section(self, normal, z=None):
        from .common import number

        z = self.z if z is None else number(z)
        n = unit(vector(normal))
        if n[2] < 0:
            n = [-x for x in n]
        need(n[2] > 1e-6, "切面平行于通孔轴线")
        span = self.r * math.hypot(*n[:2]) / n[2]
        need(min(z, self.h - z) > span + 1e-6, "切面为空、与端面相切或截断，须移动切面")
        loops = _loops(self.points, self.faces, n, z * n[2])
        rings = _ellipses(self._shape, n, z, self.expected)
        unmatched = set(range(len(loops)))
        missing = []
        issues = []
        for ring in rings:
            cx, cy, _ = ring["center_mm"]
            ground = {"center_mm": [cx, cy, 0], "radius_mm": ring["minor_mm"]}
            costs = []
            for j in sorted(unmatched):
                flat = {"points_mm": [[x, y, 0] for x, y, _ in loops[j]["points_mm"]]}
                error = _error(flat, ground)
                if error is not None:
                    costs.append((error / n[2], j))
            if not costs:
                missing.append(ring["id"])
                issues.append(f"缺少第 {ring['id']} 环")
                continue
            bound, j = min(costs)
            unmatched.remove(j)
            loop = loops[j]
            xy = loop["points_mm"]
            area = abs(
                math.fsum(a[0] * b[1] - a[1] * b[0] for a, b in pairwise(xy))
            ) / (2 * n[2])
            loop.update(
                kind=ring["kind"],
                cad_id=ring["id"],
                distance_bound_mm=bound,
                area_delta_mm2=area - ring["area_mm2"],
                perimeter_delta_mm=loop["perimeter_mm"] - ring["perimeter_mm"],
            )
            if bound > self.tol:
                issues.append(f"第 {ring['id']} 环斜面误差上界超限")
        if unmatched:
            issues.append("教学网格存在额外交环")
        thin = self.wall <= max(self.guard, 2 * self.tol)
        if thin:
            issues.append("薄壁或邻孔过近，需独立量测")
        return outcome(
            issues,
            uncertain=thin,
            part=self.part,
            source_sha256=self.design_sha,
            mesh_sha256=self.mesh_sha,
            mesh_source="provided" if self.provided else "occt_tessellation",
            normal=n,
            axis_z_mm=z,
            cad_rings=rings,
            mesh_loops=loops,
            missing=missing,
            unmatched=sorted(unmatched),
            min_wall_mm=self.wall,
            material_area_mm2=sum(
                r["area_mm2"] * (1 if r["kind"] == "cut" else -1) for r in rings
            ),
        )


def compare_planes(data):
    from .common import items

    fields(data, "design normals")
    probe = SectionProbe(data["design"])
    return [probe.section(n) for n in items(data["normals"], 12, 1)]


def drawing(report):
    """Use orthonormal in-plane coordinates so inclined ellipses are not flattened."""
    nx, ny, nz = report["normal"]
    h = math.hypot(nx, ny)
    a, b = (nx / h, ny / h) if h else (1, 0)

    def project(pt):
        x, y, z = pt
        return nz * (a * x + b * y) - h * (z - report["axis_z_mm"]), -b * x + a * y

    scale = 190 / max(r["major_mm"] for r in report["cad_rings"])
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" height="480"><rect width="960" height="480" fill="#101b29"/>'
    ]
    for i, label in enumerate(("MESH", "OCCT")):
        px = 240 + i * 480
        parts.append(
            f'<text x="{px}" y="32" fill="#ecf4fd" font-size="17" text-anchor="middle">{label}</text><g transform="translate({px} 256) scale({scale} {-scale})" fill="none" stroke-width="{1.7 / scale}">'
        )
        for ring in report["cad_rings"] if i else report["mesh_loops"]:
            colour = {"hole": "#ffb678", "cut": "#46dbc8"}.get(
                ring.get("kind"), "#fc5666"
            )
            if i:
                x, y = project(ring["center_mm"])
                parts.append(
                    f'<ellipse cx="{x}" cy="{y}" rx="{ring["major_mm"]}" ry="{ring["minor_mm"]}" stroke="{colour}"/>'
                )
            else:
                pairs = " ".join(
                    f"{x:.8g},{y:.8g}" for x, y in map(project, ring["points_mm"])
                )
                parts.append(f'<polyline points="{pairs}" stroke="{colour}"/>')
        parts.append("</g>")
    return "".join(parts) + "</svg>"
