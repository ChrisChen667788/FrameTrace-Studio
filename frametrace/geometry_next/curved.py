"""Analytic wire construction and independent STEP wall and GLB reconstruction checks."""

from collections import Counter
from math import atan2, cos, dist, hypot, sin, tau
from struct import calcsize, iter_unpack

from ..production import need
from ..studio_ops.n034 import read_glb
from ..studio_ops.v204 import boolean, deliver
from .multiview import near


def wire(obj):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

    maker = BRepBuilderAPI_MakeWire()
    if "d" in obj:
        axis = gp_Ax2(gp_Pnt(obj["x"], obj["y"], 0), gp_Dir(0, 0, 1))
        maker.Add(BRepBuilderAPI_MakeEdge(gp_Circ(axis, obj["d"] / 2)).Edge())
    else:
        for e in obj["edges"]:
            a, b = gp_Pnt(*e["a"], 0), gp_Pnt(*e["b"], 0)
            if e["sweep"]:
                x, y = e["center"]
                u = atan2(a.Y() - y, a.X() - x) + e["sweep"] / 2
                p = gp_Pnt(x + e["r"] * cos(u), y + e["r"] * sin(u), 0)
                arc = GC_MakeArcOfCircle(a, p, b)
                need(arc.IsDone(), "圆弧退化")
                edge = BRepBuilderAPI_MakeEdge(arc.Value())
            else:
                edge = BRepBuilderAPI_MakeEdge(a, b)
            need(edge.IsDone(), "轮廓边构造失败")
            maker.Add(edge.Edge())
            need(maker.IsDone(), "相邻边精度或方向冲突")
    return maker.Wire()


def cut_prism(w, z, top):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Trsf, gp_Vec

    from ..cad_kernel import BRepCheck_Analyzer

    face = BRepBuilderAPI_MakeFace(w, True)
    need(
        face.IsDone() and BRepCheck_Analyzer(face.Face()).IsValid(),
        "轮廓面自交或非平面",
    )
    move = gp_Trsf()
    move.SetTranslation(gp_Vec(0, 0, z))
    base = BRepBuilderAPI_Transform(face.Face(), move, True).Shape()
    shape = BRepPrimAPI_MakePrism(base, gp_Vec(0, 0, top - z))
    need(shape.IsDone(), "轮廓拉伸失败")
    return shape.Shape()


def walls(obj, top):
    low = obj.get("z", 0)
    name = obj.get("id", "outer")
    if "d" in obj:
        return [
            {
                "id": name,
                "z": low,
                "top": top,
                "cylinder": [obj["x"], obj["y"], obj["d"] / 2],
                "length": tau * obj["d"] / 2,
                "ends": None,
            }
        ]
    out = []
    for j, e in enumerate(obj["edges"]):
        r = e.get("r")
        out.append(
            {
                "id": f"{name}.{j}",
                "sweep": e["sweep"],
                "z": low,
                "top": top,
                "cylinder": [*e["center"], r] if r else None,
                "length": r * abs(e["sweep"]) if r else dist(e["a"], e["b"]),
                "ends": [e["a"], e["b"]],
            }
        )
    return out


def check_step(path, nominal, bounds):
    """Read the exported file afresh. Match every side face once by independent observations."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopoDS import TopoDS

    from .. import cad_kernel as k

    reader = k.STEPControl_Reader()
    need(
        reader.ReadFile(str(path)) == k.IFSelect_RetDone
        and reader.TransferRoots() == 1,
        "STEP 结构无法重读",
    )
    solid = reader.OneShape()
    error = max(abs(a - b) for a, b in zip(k._bounds(solid), bounds, strict=True))
    need(error <= 1e-5, "STEP 外形包围盒有误")
    observed = []
    for face, surf in k._faces(solid):
        box = k._bounds(face)
        if box[5] - box[2] < 1e-6:
            continue
        cyl = None
        if surf.GetType() == k.GeomAbs_Cylinder:
            axis = surf.Cylinder().Axis()
            dx, dy, _ = axis.Direction().Coord()
            need(hypot(dx, dy) < 1e-9, "轴向偏差")
            cyl = [*axis.Location().Coord()[:2], surf.Cylinder().Radius()]
        else:
            need(
                surf.GetType() == k.GeomAbs_Plane
                and abs(surf.Plane().Axis().Direction().Z()) < 1e-9,
                "侧面倾斜或曲面类型不对",
            )
        props = k.GProp_GProps()
        k.BRepGProp.SurfaceProperties_s(face, props)
        ends = []
        vertices = k.TopExp_Explorer(face, TopAbs_VERTEX)
        while vertices.More():
            pt = BRep_Tool.Pnt_s(TopoDS.Vertex(vertices.Current())).Coord()[:2]
            if not any(near(p, pt) for p in ends):
                ends.append(pt)
            vertices.Next()
        observed.append(
            {
                "z": box[2],
                "top": box[5],
                "center": props.CentreOfMass().Coord()[:2],
                "length": props.Mass() / (box[5] - box[2]),
                "cylinder": cyl,
                "ends": ends,
            }
        )
    need(len(nominal) == len(observed), "实体侧壁数不符")
    verification = []
    for n in nominal:
        matches = []
        for o in observed:
            if bool(n["cylinder"]) != bool(o["cylinder"]):
                continue
            errors = [abs(n[k] - o[k]) for k in ("z", "top", "length")]
            errors.append(dist(wall_center(n), o["center"]))
            if n["cylinder"]:
                errors.append(dist(n["cylinder"], o["cylinder"]))
            if n["ends"]:
                if len(o["ends"]) != 2:
                    continue
                errors.append(
                    min(
                        max(dist(a, b) for a, b in zip(n["ends"], ends))
                        for ends in [o["ends"], o["ends"][::-1]]
                    )
                )
            if max(errors) < 1e-5:
                matches.append((o, max(errors)))
        need(len(matches) == 1, "侧壁尺寸、位置、深度或端点无法复核 " + n["id"])
        match, err = matches[0]
        observed.remove(match)
        verification.append({"id": n["id"], "measured": match, "max_error_mm": err})
    return {"bounds_error_mm": error, "walls": verification}


def matches_face(wall, points, eps):
    """A planar chord must be within its segment. A curve must also match its arc span."""
    if any(p[2] < wall["z"] - eps or p[2] > wall["top"] + eps for p in points):
        return False
    if wall["cylinder"]:
        x, y, r = wall["cylinder"]
        if any(abs(hypot(u - x, v - y) - r) > eps for u, v, z in points):
            return False
        if not wall["ends"]:
            return True
        a = wall["ends"][0]
        start = atan2(a[1] - y, a[0] - x)
        orient = 1 if wall["sweep"] > 0 else -1
        gaps = [((atan2(v - y, u - x) - start) * orient) % tau for u, v, _ in points]
        return all(g < abs(wall["sweep"]) + eps / r or tau - g <= eps / r for g in gaps)
    from .drawing import dist as to_segment

    return all(to_segment([u, v], *wall["ends"]) <= eps for u, v, _ in points)


def assign(points, nominal, measures, eps):
    if max(p[2] for p in points) - min(p[2] for p in points) < 1e-7:
        return
    hits = [n for n in nominal if matches_face(n, points, eps)]
    need(len(hits) == 1, "网格三角面无法对应唯一标称侧壁")
    w = hits[0]
    m = measures[w["id"]]
    a, b, c = points
    u = [b[i] - a[i] for i in range(3)]
    v = [c[i] - a[i] for i in range(3)]
    area = hypot(*(u[i] * v[(i + 1) % 3] - u[(i + 1) % 3] * v[i] for i in range(3))) / 2
    need(area > 0, "网格面退化")
    m["area_mm2"] += area
    m["triangles"] += 1
    if w["cylinder"]:
        r = w["cylinder"][2]
        chord = max(dist(p[:2], q[:2]) for p, q in [(a, b), (b, c), (a, c)])
        m["sag_mm"] = max(m["sag_mm"], r - max(0, r * r - chord * chord / 4) ** 0.5)


def wall_center(n):
    if n["cylinder"]:
        x, y, r = n["cylinder"]
        if not n["ends"]:
            return x, y
        a = n["ends"][0]
        t = n["sweep"] / 2
        mid = atan2(a[1] - y, a[0] - x) + t
        arm = r * sin(t) / t
        return x + arm * cos(mid), y + arm * sin(mid)
    a, b = n["ends"]
    return (a[0] + b[0]) / 2, (a[1] + b[1]) / 2


def check_mesh(path, bounds, volume, levels, nominal=()):
    """Validate the exported triangle data in millimetres rather than trusting accessor hints."""
    g, b = read_glb(path.read_bytes())
    need(
        len(g["nodes"]) == len(g["meshes"]) == 1
        and set(g["nodes"][0]) <= {"mesh", "name"}
        and g["nodes"][0]["mesh"] == 0,
        "非单一坐标系",
    )

    def vector(i, fmt, component):
        a = g["accessors"][i]
        v = g["bufferViews"][a["bufferView"]]
        off = v["byteOffset"]
        n = calcsize(fmt) * a["count"]
        need(
            a["componentType"] == component
            and v["byteLength"] == n
            and 0 <= off <= len(b) - n,
            "网格缓冲异常",
        )
        return list(iter_unpack(fmt, b[off : off + n]))

    pts = [tuple(round(c * 1000, 7) for c in p) for p in vector(0, "<3f", 5126)]
    eps = max(0.00001, max(abs(x) for x in bounds) * 1.4e-7)
    measures = {n["id"]: {"triangles": 0, "area_mm2": 0, "sag_mm": 0} for n in nominal}
    edges = Counter()
    six = 0
    tris = 0
    used = set()
    for prim in g["meshes"][0]["primitives"]:
        need(
            prim["attributes"]["POSITION"] == 0 and prim.get("mode", 4) == 4,
            "预览网格格式错误",
        )
        ix = [n for (n,) in vector(prim["indices"], "<I", 5125)]
        need(len(ix) % 3 == 0 and max(ix) < len(pts), "三角索引错误")
        used.update(ix)
        for j in range(0, len(ix), 3):
            a, b1, c = [pts[i] for i in ix[j : j + 3]]
            if nominal:
                assign((a, b1, c), nominal, measures, eps)
            edges.update([(a, b1), (b1, c), (c, a)])
            six += sum(
                a[i]
                * (b1[(i + 1) % 3] * c[(i + 2) % 3] - b1[(i + 2) % 3] * c[(i + 1) % 3])
                for i in range(3)
            )
            tris += 1
    need(
        len(used) == len(pts)
        and all(a != b and n == edges[b, a] == 1 for (a, b), n in edges.items()),
        "网格非闭合、反向或含孤点",
    )
    box = [fn(v) for fn in (min, max) for v in zip(*pts)]
    err = max(abs(x - y) for x, y in zip(box, bounds, strict=True))
    need(
        err <= 0.021 and all(any(abs(z - p[2]) < 0.001 for p in pts) for z in levels),
        "坐标比例、边界或孔底不符",
    )
    need(abs(six / 6 - volume) < 0.005 * volume, "网格有向体积差超过 0.5%")
    for n in nominal:
        m = measures[n["id"]]
        m["nominal_mm2"] = n["length"] * (n["top"] - n["z"])
        need(
            m["triangles"] > 0
            and abs(m["area_mm2"] - m["nominal_mm2"]) < 0.001 * m["nominal_mm2"]
            and m["sag_mm"] < 0.021,
            "网格侧壁面积或弦高超限 " + n["id"],
        )
    return {
        "walls": measures,
        "triangles": tris,
        "bounds_mm": box,
        "max_error_mm": err,
        "volume_mm3": six / 6,
        "levels_mm": sorted(levels),
        "measurable": False,
    }


def build(ctx, model):
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape

    t = model["header"]["thickness"]
    base = model["profile"]
    box = base["box"]
    bounds = [*box[:2], 0, *box[2:], t]
    outline = wire(base)
    shape = cut_prism(outline, 0, t)
    expected = base["area"] * t
    nominal = walls(base, t)
    levels = {0, t}
    ordered = sorted(model["features"], key=lambda h: -h["area"])
    wires = [outline]
    for i, h in enumerate(ordered):
        inner = wire(h)
        lid = t
        for other in ordered[:i]:
            if (
                "d" in other
                and "d" in h
                and near([other["x"], other["y"]], [h["x"], h["y"]])
            ):
                need(
                    other["z"] > h["z"] + 0.1
                    and other["depth"] + other["depth_tol"]
                    < h["depth"] - h["depth_tol"],
                    "同轴孔肩次序或深度公差冲突",
                )
                need(
                    other["d"] + other["deviation"][0] > h["d"] + h["deviation"][1],
                    "同轴孔直径公差冲突",
                )
                lid = other["z"]
        for prior in wires:
            gap = BRepExtrema_DistShapeShape(prior, inner)
            need(gap.IsDone() and gap.Value() >= 0.1, "名义边界间距不足 0.1 mm")
        wires.append(inner)
        levels.add(h["z"])
        shape = boolean(
            shape, cut_prism(inner, h["z"] if not h["through"] else -1, t + 1)
        )
        expected -= (lid - h["z"]) * h["area"]
        nominal.extend(walls(h, lid))
    need(expected > 0, "体积非正")
    report = deliver(ctx, shape, expected, "registered")
    proof = check_step(ctx.out / "registered.step", nominal, bounds)
    proof["mesh"] = check_mesh(
        ctx.out / "registered.glb", bounds, expected, levels, nominal
    )
    return report, proof
