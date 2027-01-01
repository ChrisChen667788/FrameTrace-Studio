"""Review a teaching mesh against OCCT transverse intersections of a drilled disc.
Z-normal by default. An explicit normal selects the closed oblique path. No vertex welding of user data.
"""

import itertools
import math

from .. import cad
from ..advisor.plant import plant_section
from ..geometry_next.bodies import tessellate
from .common import distance_to_segment, fields, ident, items, need, number, outcome


def _validate(d):
    fields(
        d, "part radius_mm depth_mm holes z_mm tolerance_mm wall_guard_mm teaching_mesh"
    )
    ident(d["part"])
    r = number(d["radius_mm"], 1, 1000)
    height = number(d["depth_mm"], 0.1, 1000)
    z = number(d["z_mm"])
    need(1e-7 < z < height - 1e-7, "空截面或与端面重合，请移动切面")
    tol = number(d["tolerance_mm"], 1e-6, min(r / 10, 1))
    guard = number(d["wall_guard_mm"], 0, 100)
    gaps = []
    for i, hole in enumerate(items(d["holes"], 12, 0)):
        fields(hole, "x y radius_mm")
        x, y = number(hole["x"]), number(hole["y"])
        bore = number(hole["radius_mm"], 0.05, r)
        gaps.append(r - math.hypot(x, y) - bore)
        for prev in d["holes"][:i]:
            gaps.append(
                math.hypot(x - prev["x"], y - prev["y"]) - bore - prev["radius_mm"]
            )
    wall = min(gaps, default=2 * r)
    need(wall > 1e-4, "孔与轮廓相切或重叠，停图核对孔位")
    return r, height, z, tol, guard, wall


def _cad(radius, height, holes, z, mesh):
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.gp import gp_Pln
    from OCP.TopAbs import TopAbs_EDGE

    from .. import cad_kernel as k

    with cad._LOCK:
        shape = k._cyl(0, 0, 0, radius, height)
        for h in holes:
            tool = k._cyl(h["x"], h["y"], -1, h["radius_mm"], height + 2)
            op = k.BRepAlgoAPI_Cut(shape, tool)
            need(op.IsDone(), "通孔布尔运算未完成")
            shape = op.Shape()
        need(k.BRepCheck_Analyzer(shape).IsValid(), "CAD 实体无效")
        cut = BRepAlgoAPI_Section(shape, gp_Pln(k.gp_Pnt(0, 0, z), k.gp_Dir(0, 0, 1)))
        need(cut.IsDone(), "CAD 求交失败")
        it = k.TopExp_Explorer(cut.Shape(), TopAbs_EDGE)
        rings = []
        while it.More():
            edge = k.TopoDS.Edge(it.Current())
            curve = BRepAdaptor_Curve(edge)
            need(
                curve.IsClosed() and curve.GetType() == GeomAbs_Circle, "切口非闭合整圆"
            )
            circ = curve.Circle()
            prop = k.GProp_GProps()
            k.BRepGProp.LinearProperties_s(edge, prop)
            rings.append(
                {
                    "center_mm": list(circ.Location().Coord()),
                    "radius_mm": circ.Radius(),
                    "perimeter_mm": prop.Mass(),
                }
            )
            it.Next()
        need(len(rings) == 1 + len(holes), "CAD 孔数不符")
        rings.sort(key=lambda x: (-x["radius_mm"], x["center_mm"]))
        for i, ring in enumerate(rings):
            ring["kind"] = "hole" if i else "cut"
        if mesh is None:
            raw = tessellate(shape)
            # Breaks at OCCT face seams are not mesh holes. Join only the
            # internally generated coincident nodes at sub-nanometre scale.
            pts = {}
            remap = []
            for v in raw["vertices"]:
                key = tuple(round(c, 8) for c in v)
                remap.append(pts.setdefault(key, len(pts)))
            mesh = {
                "points_mm": [list(v) for v in pts],
                "triangles": [[remap[i] for i in tri] for tri in raw["faces"]],
            }
    return mesh, rings


def _error(loop, ring):
    # Extremal radius over each segment occurs at an endpoint or the orthogonal foot.
    p = loop["points_mm"]
    o, r = ring["center_mm"], ring["radius_mm"]
    err = max(abs(math.dist(v, o) - r) for v in p)
    winding = []
    for a, b in itertools.pairwise(p):
        err = max(err, r - distance_to_segment(o, a, b))
        u, v = a[0] - o[0], a[1] - o[1]
        w, t = b[0] - o[0], b[1] - o[1]
        winding.append(math.atan2(u * t - v * w, u * w + v * t))
    if (
        abs(math.fsum(winding)) < math.tau - 1e-6
        or math.fsum(map(abs, winding)) > math.tau + 1e-6
    ):
        return None
    return err


def _svg(loops, rings, r):
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="920" height="486" viewBox="0 0 920 486">',
        '<rect width="920" height="486" fill="#101b29"/>',
    ]
    for index, title in enumerate(("TEACHING MESH", "OCCT SECTION")):
        x = 230 + index * 460
        out.append(
            f'<text x="{x}" y="35" font-family="sans-serif" font-size="18" text-anchor="middle" fill="#c5dcea">{title}</text>'
        )
        out.append(
            f'<g transform="translate({x} 255) scale({195 / r} {-195 / r})" stroke-width="{1.5 * r / 195}" fill="none">'
        )
        if index:
            for q in rings:
                cx, cy, _ = q["center_mm"]
                color = "#f7bb77" if q["kind"] == "hole" else "#6ce2ce"
                out.append(
                    f'<circle cx="{cx}" cy="{cy}" r="{q["radius_mm"]}" stroke="{color}"/>'
                )
        else:
            for loop in loops:
                points = " ".join(f"{a:.8g},{b:.8g}" for a, b, _ in loop["points_mm"])
                c = {"cut": "#6ce2ce", "hole": "#f7bb77"}.get(
                    loop.get("kind"), "#ff6a74"
                )
                out.append(f'<polyline points="{points}" stroke="{c}"/>')
        out.append("</g>")
    return "".join(out) + "</svg>"


def section(d):
    if "normal" in d:
        from .oblique import SectionProbe, drawing

        design = {k: v for k, v in d.items() if k != "normal"}
        out = SectionProbe(design).section(d["normal"])
        return {**out, "svg": drawing(out)}
    r, h, z, tol, guard, wall = _validate(d)
    try:
        mesh, rings = _cad(r, h, d["holes"], z, d["teaching_mesh"])
    except RuntimeError as exc:
        raise ValueError("几何内核未返回可信截面，请检查孔位尺寸") from exc
    fields(mesh, "points_mm triangles")
    loops = plant_section(dict(**mesh, normal=[0, 0, 1], offset_mm=z))["loops"]
    need(loops, "教学网格上截面为空")
    need(len(loops) <= 24, "截面过于复杂，退回 CAD 复查")
    issues = []
    missing = []
    free = set(range(len(loops)))
    for i, ring in enumerate(rings):
        cost = [
            (err, k)
            for k in sorted(free)
            if (err := _error(loops[k], ring)) is not None
        ]
        if not cost:
            missing.append(i)
            issues.append(f"CAD 第 {i + 1} 环未成对")
            continue
        err, k = min(cost)
        free.remove(k)
        loops[k].update(
            kind=ring["kind"],
            cad_index=i,
            radial_bound_mm=err,
            perimeter_delta_mm=loops[k]["perimeter_mm"] - ring["perimeter_mm"],
        )
        if err > tol or err >= ring["radius_mm"]:
            issues.append(f"第 {i + 1} 环径向偏差超限")
    if free:
        issues.append("教学网格存在额外交环")
    if wall <= max(guard, 2 * tol):
        issues.append("薄壁或邻孔过近，须人工量测")
    return outcome(
        issues,
        uncertain=wall <= max(guard, 2 * tol),
        part=d["part"],
        plane_z_mm=z,
        min_wall_mm=wall,
        mesh_source="provided"
        if d["teaching_mesh"] is not None
        else "occt_tessellation",
        mesh_loops=loops,
        cad_rings=rings,
        missing=missing,
        unmatched=sorted(free),
        scope="Z 向等截面圆板和通孔。输出仅适用于所选切片，内生网格非独立工程原件。",
        svg=_svg(loops, rings, r),
    )
