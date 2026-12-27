"""OCCT analytic solids and STEP round-trip verification. Not a general STEP importer."""

import json
import math
import struct

import OCP
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCP.Bnd import Bnd_Box
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane
from OCP.IFSelect import IFSelect_RetDone
from OCP.Message import Message, Message_Warning
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Ax2, gp_Pnt, gp_Dir


def _cyl(x, y, z, r, h):
    axis = gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1))
    return BRepPrimAPI_MakeCylinder(axis, r, h).Shape()


def write_step(p, dims, path):
    w, h, r, xy = dims
    t = p["thickness"]
    if p["kind"] in ("flange", "sleeve"):
        solid = _cyl(0, 0, -t / 2, w / 2, t)
    else:
        solid = BRepPrimAPI_MakeBox(gp_Pnt(-w / 2, -h / 2, -t / 2), w, h, t).Shape()
    for (cx, cy), radius in [((0, 0), r)] + [(pt, p["hole_diameter"] / 2) for pt in xy]:
        op = BRepAlgoAPI_Cut(solid, _cyl(cx, cy, -t / 2 - 1, radius, t + 2))
        if not op.IsDone():
            raise ValueError("开孔失败，检查尺寸与孔位。")
        solid = op.Shape()
    # OCCT's default Info channel prints full filenames to stdout.
    levels = [(x, x.GetTraceLevel()) for x in Message.DefaultMessenger_s().Printers()]
    try:
        for x, level in levels:
            if level.value < Message_Warning.value:
                x.SetTraceLevel(Message_Warning)
        writer = STEPControl_Writer()
        if (
            writer.Transfer(solid, STEPControl_AsIs) != IFSelect_RetDone
            or writer.Write(str(path)) != IFSelect_RetDone
        ):
            raise ValueError("不能写入 STEP。")
    finally:
        for x, level in levels:
            x.SetTraceLevel(level)


def _faces(shape):
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = TopoDS.Face(exp.Current())
        yield face, BRepAdaptor_Surface(face)
        exp.Next()


def _bounds(shape):
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    return list(box.CornerMin().Coord() + box.CornerMax().Coord())


def inspect(p, dims, path):
    w, h, r, centres = dims
    t = p["thickness"]
    flange = p["kind"] in ("flange", "sleeve")
    reader = STEPControl_Reader()
    if reader.ReadFile(str(path)) != IFSelect_RetDone or reader.TransferRoots() != 1:
        raise ValueError("STEP 无法还原为单个根对象。")
    solid = reader.OneShape()
    checker = BRepCheck_Analyzer(solid)
    exp = TopExp_Explorer(solid, TopAbs_SOLID)
    solids = 0
    while exp.More():
        solids += 1
        exp.Next()
    actual = _bounds(solid)
    expected = [-w / 2, -h / 2, -t / 2, w / 2, h / 2, t / 2]
    errors = [abs(a - b) for a, b in zip(actual, expected)]
    errors.extend(abs((actual[i + 3] - actual[i]) - v) for i, v in enumerate((w, h, t)))
    # Re-extract all analytic cylindrical surfaces, including extent along z.
    expected_holes = [("centre", 0, 0, r * 2)] + [
        (f"mount-{i + 1}", x, y, p["hole_diameter"]) for i, (x, y) in enumerate(centres)
    ]
    expected_cylinders = expected_holes + ([("shell", 0, 0, w)] if flange else [])
    cylinders = []
    planes = 0
    other = 0
    for face, surface in _faces(solid):
        if surface.GetType() == GeomAbs_Cylinder:
            cylinder = surface.Cylinder()
            direction = cylinder.Axis().Direction()
            x, y, _ = cylinder.Axis().Location().Coord()
            zbox = _bounds(face)
            errors.extend(
                (
                    abs(zbox[2] + t / 2),
                    abs(zbox[5] - t / 2),
                    math.hypot(direction.X(), direction.Y()) * t,
                )
            )
            cylinders.append(
                (x, y, 2 * cylinder.Radius(), face.Orientation() == TopAbs_REVERSED)
            )
        elif surface.GetType() == GeomAbs_Plane:
            planes += 1
        else:
            other += 1
    measured_count = sum(c[3] for c in cylinders) - 1
    topology_ok = (
        len(cylinders) == len(expected_cylinders)
        and measured_count == len(centres)
        and planes == (2 if flange else 6)
        and not other
    )
    readings = []
    for key, u, v, diam in expected_cylinders:
        if not cylinders:
            topology_ok = False
            break
        match = min(cylinders, key=lambda j: math.dist((u, v, diam), j[:3]))
        cylinders.remove(match)
        x, y, d, internal = match
        if internal != (key != "shell"):
            topology_ok = False
        position_error = math.hypot(x - u, y - v)
        errors.extend([position_error, abs(d - diam)])
        readings.append(
            {
                "feature": key,
                "centre_mm": [x, y],
                "diameter_mm": d,
                "position_error_mm": position_error,
                "diameter_error_mm": abs(d - diam),
            }
        )
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(solid, props, True, False, False)
    area = math.pi * (w / 2) ** 2 if flange else w * h
    expected_volume = t * (
        area - math.pi * (r * r + len(centres) * (p.get("hole_diameter", 0) / 2) ** 2)
    )
    actual_volume = props.Mass()
    err = abs(actual_volume - expected_volume) / expected_volume
    geom_ok = checker.IsValid() and solids == 1
    passed = bool(geom_ok and topology_ok and max(errors) <= 1e-5 and err <= 1e-8)
    return solid, {
        "passed": passed,
        "kind": p["kind"],
        "engine": "Open CASCADE / OCP " + OCP.__version__,
        "geometry_valid": bool(geom_ok),
        "solid_count": solids,
        "topology_valid": bool(topology_ok),
        "hole_count": measured_count,
        "unit": "mm",
        "volume_mm3": actual_volume,
        "expected_volume_mm3": expected_volume,
        "relative_volume_error": err,
        "max_error_mm": max(errors),
        "limits": {"max_error_mm": 1e-5, "relative_volume_error": 1e-8},
        "bbox_mm": actual,
        "dimensions_mm": [actual[i + 3] - actual[i] for i in range(3)],
        "cylinders": readings,
        "manufacturing_approved": False,
        "scope": "自建 STEP 数学回读，仅检查标称几何。未验证原图正确性、材料、制造公差或装配。",
    }


def write_mesh(shape, path, p):
    """Build a lightweight PBR GLB from the *read-back* surfaces, metre coordinates."""
    mesh = BRepMesh_IncrementalMesh(shape, 0.02, False, 0.09, False)
    if not mesh.IsDone():
        raise ValueError("预览剖分失败。")
    pos, norm = [], []
    indices = [[], [], []]
    for face, surface in _faces(shape):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            raise ValueError("预览缺少面。")
        reverse = face.Orientation() == TopAbs_REVERSED
        start = len(pos)
        if surface.GetType() == GeomAbs_Cylinder:
            axis = surface.Cylinder().Axis()
            cx, cy, _ = axis.Location().Coord()
            plane = None
            slot = 2 if reverse else 1
        else:
            plane = surface.Plane().Axis().Direction().Coord()
            slot = 0 if abs(plane[2]) > 0.9 else 1
        for i in range(1, tri.NbNodes() + 1):
            x, y, z = tri.Node(i).Transformed(loc.Transformation()).Coord()
            pos.append((x / 1000, y / 1000, z / 1000))
            if plane:
                normal = plane
            else:
                d = math.hypot(x - cx, y - cy)
                normal = ((x - cx) / d, (y - cy) / d, 0)
            norm.append(tuple(-c if reverse else c for c in normal))
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = (j - 1 + start for j in tri.Triangle(i).Get())
            indices[slot].extend((a, c, b) if reverse else (a, b, c))
    buf = bytearray()
    views, access = [], []

    def store(rows, kind):
        vec = kind == "VEC3"
        start = len(buf)
        for row in rows:
            buf.extend(struct.pack("<3f", *row) if vec else struct.pack("<I", row))
        idx = len(views)
        views.append(
            {
                "buffer": 0,
                "byteOffset": start,
                "byteLength": len(buf) - start,
                "target": 34962 if vec else 34963,
            }
        )
        item = {
            "bufferView": idx,
            "componentType": 5126 if vec else 5125,
            "type": kind,
            "count": len(rows),
        }
        if idx == 0:
            item.update(
                min=[min(axis) for axis in zip(*rows)],
                max=[max(axis) for axis in zip(*rows)],
            )
        access.append(item)
        return idx

    attrs = {"POSITION": store(pos, "VEC3"), "NORMAL": store(norm, "VEC3")}
    primitives = [
        {"attributes": attrs, "indices": store(v, "SCALAR"), "material": j}
        for j, v in enumerate(indices)
        if v
    ]
    materials = [
        {
            "name": label,
            "pbrMetallicRoughness": {
                "baseColorFactor": rgb + [1.0],
                "metallicFactor": m,
                "roughnessFactor": rough,
            },
        }
        for label, rgb, m, rough in [
            ("Face", [0.64, 0.72, 0.80], 0.60, 0.31),
            ("Edge", [0.39, 0.49, 0.60], 0.53, 0.36),
            ("Bores", [0.24, 0.31, 0.40], 0.48, 0.4),
        ]
    ]
    gltf = {
        "asset": {"version": "2.0", "generator": "FrameTrace CAD"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"mesh": 0, "name": p["kind"]}],
        "meshes": [{"primitives": primitives}],
        "materials": materials,
        "accessors": access,
        "bufferViews": views,
        "buffers": [{"byteLength": len(buf)}],
    }
    raw = json.dumps(gltf, separators=(",", ":"), allow_nan=False).encode()
    raw += b" " * ((-len(raw)) % 4)
    path.write_bytes(
        struct.pack("<4sII", b"glTF", 2, 28 + len(raw) + len(buf))
        + struct.pack("<I4s", len(raw), b"JSON")
        + raw
        + struct.pack("<I4s", len(buf), b"BIN\x00")
        + buf
    )
    return {
        "triangles": sum(map(len, indices)) // 3,
        "vertices": len(pos),
        "unit": "m",
        "linear_deflection_mm": 0.02,
        "angular_deflection_rad": 0.09,
        "finish": "金属外观示意，无材料认证",
    }


def binary_stl(params, dims, file):
    """Only a workspace-owned STEP with a verified digest is allowed here."""
    from io import BytesIO
    from OCP.StlAPI import StlAPI_Writer

    shape, receipt = inspect(params, dims, file)
    if not receipt["passed"]:
        raise ValueError("STEP 复检失败，不能派生 STL。")
    mesh = BRepMesh_IncrementalMesh(shape, 0.02, False, 0.09, False)
    writer = StlAPI_Writer()
    writer.ASCIIMode = False
    target = BytesIO()
    if not mesh.IsDone() or not writer.Write(shape, target):
        raise ValueError("STL 剖分或写出失败。")
    data = target.getvalue()
    if len(data) <= 84 or len(data) != 84 + 50 * struct.unpack_from("<I", data, 80)[0]:
        raise ValueError("STL 三角数量异常。")
    return data
