"""OCCT one-solid STEP metrology. All values are in mm, seconds, kg, degrees."""

import itertools
import math
from statistics import median

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import (
    BRepBuilderAPI_MakeFace,
    BRepBuilderAPI_MakeVertex,
    BRepBuilderAPI_Transform,
)
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.gp import gp_Ax1, gp_Dir, gp_Lin, gp_Pln, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
from OCP.STEPControl import STEPControl_Reader
from OCP.TopAbs import (
    TopAbs_EDGE,
    TopAbs_FACE,
    TopAbs_IN,
    TopAbs_ON,
    TopAbs_OUT,
    TopAbs_REVERSED,
    TopAbs_SOLID,
    TopAbs_WIRE,
)
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

from .cad_kernel import _bounds as bounds
from .cad_kernel import _faces
from .cg_field import require
from .fusion import sha

EPS = 1e-6
ZERO = (0.0, 0.0, 0.0)
Z = (0.0, 0.0, 1.0)


def finite(*values):
    require(
        all(
            type(v) in (int, float) and math.isfinite(v) and abs(v) <= 1e12
            for v in values
        ),
        "超出计算域",
    )


def vector(v):
    require(isinstance(v, (tuple, list)) and len(v) == 3, "需要三维坐标")
    finite(*v)
    return tuple(v)


def unit(v):
    n = math.hypot(*vector(v))
    require(n > 1e-12, "零向量")
    return tuple(x / n for x in v)


def entities(s, kind):
    it = TopExp_Explorer(s, kind)
    while it.More():
        yield it.Current()
        it.Next()


def props(shape, dim=3):
    p = GProp_GProps()
    if dim == 3:
        BRepGProp.VolumeProperties_s(shape, p, True)
    if dim == 2:
        BRepGProp.SurfaceProperties_s(shape, p)
    if dim == 1:
        BRepGProp.LinearProperties_s(shape, p)
    return p


def volume(s):
    return props(s).Mass()


def valid(s):
    require(
        not s.IsNull() and s.ShapeType() == TopAbs_SOLID,
        "需要单个实体，禁止丢弃复合件的其他几何",
    )
    analyzer = BRepCheck_Analyzer(s, True, False, True)
    require(analyzer.IsValid() and volume(s) > 1.0e-8, "实体无效或方向错误")
    return s


def read_step(path, expected=None):
    require(
        path.is_file()
        and not path.is_symlink()
        and path.suffix.lower() in (".step", ".stp")
        and 0 < path.stat().st_size <= 256 * 1024**2,
        "STEP 原件无效",
    )
    pin = sha(path)
    require(expected is None or pin == expected, "原件摘要不符")
    r = STEPControl_Reader()
    require(
        r.ReadFile(str(path)) == IFSelect_RetDone
        and r.NbRootsForTransfer() == 1
        and r.TransferRoots() == 1,
        "STEP 读取失败或多根",
    )
    s = valid(r.OneShape())
    require(pin == sha(path), "读取期间原件改变")
    return s, pin


def describe(s):
    b = bounds(s)
    return {
        "volume_mm3": volume(s),
        "area_mm2": props(s, 2).Mass(),
        "bounds_mm": b,
        "size_mm": [b[i + 3] - b[i] for i in range(3)],
        "faces": sum(1 for _ in entities(s, TopAbs_FACE)),
    }


def balance(s, density_kg_m3):
    finite(density_kg_m3)
    require(density_kg_m3 > 0, "密度错误")
    p = props(s)
    k = density_kg_m3 * 1e-9
    return {
        "kg": p.Mass() * k,
        "center_mm": p.CentreOfMass().Coord(),
        "inertia_kg_mm2": [
            [p.MatrixOfInertia().Value(i, j) * k for j in range(1, 4)]
            for i in range(1, 4)
        ],
    }


def classify(s, point):
    state = BRepClass3d_SolidClassifier(s, gp_Pnt(*vector(point)), EPS).State()
    require(state in (TopAbs_IN, TopAbs_OUT, TopAbs_ON), "无法定位")
    return {TopAbs_IN: "inside", TopAbs_OUT: "outside", TopAbs_ON: "boundary"}[state]


def ray(s, start, end):
    start, end = vector(start), vector(end)
    length = math.dist(start, end)
    require(length > EPS, "测线太短")
    axis = unit([b - a for a, b in zip(start, end)])
    finder = IntCurvesFace_ShapeIntersector()
    finder.Load(s, EPS)
    finder.Perform(gp_Lin(gp_Pnt(*start), gp_Dir(*axis)), 0.0, length)
    require(finder.IsDone(), "射线求交失败")
    points = [0.0]
    for v in sorted(finder.WParameter(i + 1) for i in range(finder.NbPnt())):
        if points[-1] + EPS < v < length - EPS:
            points.append(v)
    points.append(length)
    spans = []
    for a, b in itertools.pairwise(points):
        where = classify(s, [x + d * (a + b) / 2 for x, d in zip(start, axis)])
        require(where != "boundary", "测线沿面，换位后再测")
        if where == "inside":
            if spans and spans[-1][1] == a:
                spans[-1][1] = b
            else:
                spans.append([a, b])
    return spans


def bores(s):
    """Full 360 degree internal cylindrical faces parallel to the part Z direction."""
    b = bounds(s)
    found = []
    for i, (face, sf) in enumerate(_faces(s)):
        if sf.GetType() != GeomAbs_Cylinder or face.Orientation() != TopAbs_REVERSED:
            continue
        cylinder = sf.Cylinder()
        if abs(cylinder.Axis().Direction().Z()) < 1 - 1e-12:
            continue
        u0, u1, *_ = BRepTools.UVBounds_s(face)
        if abs(u1 - u0 - 2 * math.pi) > 1.0e-7:
            continue
        x, y, _ = cylinder.Location().Coord()
        a = bounds(face)
        core = ray(s, (x, y, b[2] - 1), (x, y, b[5] + 1))
        found.append(
            {
                "face": i,
                "xy": (x, y),
                "radius": cylinder.Radius(),
                "z": (a[2], a[5]),
                "open_axis": not core,
                "through": not core
                and abs(a[2] - b[2]) < EPS
                and abs(a[5] - b[5]) < EPS,
            }
        )
    return sorted(found, key=lambda f: (f["xy"], f["radius"]))


def bolt_pattern(holes, origin=(0, 0)):
    require(len(holes) >= 2, "孔数不足")
    radii = []
    angles = []
    for hole in holes:
        x, y = (a - b for a, b in zip(hole["xy"], origin))
        radii.append(math.hypot(x, y))
        angles.append(math.degrees(math.atan2(y, x)) % 360)
    angles.sort()
    pitch = [y - x for x, y in zip(angles, angles[1:] + [angles[0] + 360])]
    return {
        "pcd_mm": 2 * median(radii),
        "radial_spread_mm": max(radii) - min(radii),
        "pitch_deg": pitch,
        "worst_pitch_deg": max(abs(a - 360 / len(holes)) for a in pitch),
    }


def ligaments(holes):
    gaps = []
    for i, a in enumerate(holes):
        for b in holes[:i]:
            if min(a["z"][1], b["z"][1]) > max(a["z"][0], b["z"][0]):
                gaps.append(
                    {
                        "faces": (a["face"], b["face"]),
                        "wall_mm": math.dist(a["xy"], b["xy"])
                        - a["radius"]
                        - b["radius"],
                    }
                )
    return sorted(gaps, key=lambda g: g["wall_mm"])


def stock_map(s, xs, ys, minimum):
    b = bounds(s)
    finite(minimum, *xs, *ys)
    require(minimum > 0 and 0 < len(xs) * len(ys) <= 10000, "检查范围无效")
    out = []
    for y in ys:
        for x in xs:
            spans = ray(s, (x, y, b[2] - 1), (x, y, b[5] + 1))
            thin = min((q - p for p, q in spans), default=None)
            out.append(
                {
                    "x": x,
                    "y": y,
                    "minimum_mm": thin,
                    "state": "void"
                    if thin is None
                    else "thin"
                    if thin < minimum - EPS
                    else "ok",
                }
            )
    return out


def op(cls, a, b):
    args = TopTools_ListOfShape()
    args.Append(a)
    tools = TopTools_ListOfShape()
    tools.Append(b)
    work = cls()
    work.SetArguments(args)
    work.SetTools(tools)
    work.SetRunParallel(False)
    work.SetNonDestructive(True)
    work.Build()
    require(
        work.IsDone()
        and not work.Shape().IsNull()
        and BRepCheck_Analyzer(work.Shape()).IsValid(),
        "布尔求解异常",
    )
    return work.Shape()


def section(s, point, normal=Z):
    plane = gp_Pln(gp_Pnt(*vector(point)), gp_Dir(*unit(normal)))
    face = BRepBuilderAPI_MakeFace(plane).Shape()
    cut = op(BRepAlgoAPI_Common, s, face)
    require(props(cut, 2).Mass() > EPS, "未切到实体")
    return cut


def section_report(cut):
    p = props(cut, 2)
    faces = list(entities(cut, TopAbs_FACE))
    wires = list(entities(cut, TopAbs_WIRE))
    return {
        "area_mm2": p.Mass(),
        "centroid": p.CentreOfMass().Coord(),
        "islands": len(faces),
        "holes": len(wires) - len(faces),
        "perimeter_mm": sum(props(w, 1).Mass() for w in wires),
    }


def bending(cut, axis):
    p = props(cut, 2)
    center = p.CentreOfMass()
    direction = unit(axis)
    require(p.Mass() > EPS, "截面退化")
    for _, sf in _faces(cut):
        require(
            sf.GetType() == GeomAbs_Plane
            and abs(sf.Plane().Axis().Direction().Dot(gp_Dir(*direction))) < 1e-10,
            "轴向应在截面内",
        )
    return p.MomentOfInertia(gp_Ax1(center, gp_Dir(*direction)))


def profiles(cut, segments=32):
    require(type(segments) is int and 4 <= segments <= 1024, "离散密度错误")
    result = []
    for edge in entities(cut, TopAbs_EDGE):
        c = BRepAdaptor_Curve(TopoDS.Edge(edge))
        low, high = c.FirstParameter(), c.LastParameter()
        result.append(
            [
                c.Value(low + (high - low) * i / segments).Coord()
                for i in range(segments + 1)
            ]
        )
    return result


def slice_stack(s, zs):
    finite(*zs)
    require(
        2 <= len(zs) <= 256 and all(a < b for a, b in itertools.pairwise(zs)),
        "层高须严格递增",
    )
    data = [section_report(section(s, (0, 0, z))) | {"z": z} for z in zs]
    estimate = sum(
        (b["z"] - a["z"]) * (a["area_mm2"] + b["area_mm2"]) / 2
        for a, b in itertools.pairwise(data)
    )
    return {
        "layers": data,
        "trapezoidal_mm3": estimate,
        "weakest_z": min(data, key=lambda d: d["area_mm2"])["z"],
    }


def pose(s, offset=ZERO, axis=Z, angle=0.0, pivot=ZERO):
    finite(angle)
    t = gp_Trsf()
    t.SetRotation(
        gp_Ax1(gp_Pnt(*vector(pivot)), gp_Dir(*unit(axis))), math.radians(angle)
    )
    v = gp_Trsf()
    v.SetTranslation(gp_Vec(*vector(offset)))
    return BRepBuilderAPI_Transform(s, v.Multiplied(t), False).Shape()


def distance(a, b):
    d = BRepExtrema_DistShapeShape()
    d.SetMultiThread(False)
    d.LoadS1(a)
    d.LoadS2(b)
    require(d.Perform() and d.NbSolution() > 0, "最近点不可用")
    return {
        "gap_mm": d.Value(),
        "left": d.PointOnShape1(1).Coord(),
        "right": d.PointOnShape2(1).Coord(),
    }


def defect(s, point):
    point = vector(point)
    v = BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Shape()
    nearest = min(
        (distance(face, v) | {"face": i} for i, (face, _) in enumerate(_faces(s))),
        key=lambda a: a["gap_mm"],
    )
    inside = classify(s, point)
    return {
        "state": inside,
        "face": nearest["face"],
        "projection": nearest["left"],
        "signed_mm": nearest["gap_mm"] * (-1 if inside == "inside" else 1),
    }


def compare(a, b):
    removed = op(BRepAlgoAPI_Cut, a, b)
    added = op(BRepAlgoAPI_Cut, b, a)
    return {
        "removed": regions(removed),
        "added": regions(added),
        "delta_mm3": volume(added) - volume(removed),
    }


def regions(s):
    return [
        {
            "volume_mm3": volume(t),
            "bounds": bounds(t),
            "center": props(t).CentreOfMass().Coord(),
        }
        for t in entities(s, TopAbs_SOLID)
    ]


def joint(a, b):
    d = distance(a, b)
    if d["gap_mm"] > EPS:
        return d | {"state": "clear", "regions": [], "overlap_mm3": 0.0}
    common = op(BRepAlgoAPI_Common, a, b)
    pieces = regions(common)
    overlap = sum(p["volume_mm3"] for p in pieces)
    if not pieces:
        return d | {"state": "contact", "regions": [], "overlap_mm3": 0.0}
    smaller = min(volume(a), volume(b))
    require(0 < overlap <= smaller + max(1e-7, smaller * 1e-7), "重叠体积异常")
    contained = abs(smaller - overlap) <= max(1.0e-8, smaller * 1e-9)
    return d | {
        "state": "contained" if contained else "overlap",
        "regions": pieces,
        "overlap_mm3": overlap,
    }


def seat_area(a, b):
    require(joint(a, b)["state"] == "contact", "实体未直接接触或已干涉")
    common_area = 0.0
    for f, _ in _faces(a):
        for g, _ in _faces(b):
            if distance(f, g)["gap_mm"] < EPS:
                common_area += props(op(BRepAlgoAPI_Common, f, g), 2).Mass()
    return common_area


def union(a, b):
    result = op(BRepAlgoAPI_Fuse, a, b)
    return {
        "volume_mm3": volume(result),
        "area_mm2": props(result, 2).Mass(),
        "bodies": len(regions(result)),
    }
