"""Axisymmetric shafts plus the checked STEP writer for studio-built primitives."""

import hashlib
import re
from math import pi

from .. import cad
from .v200 import dump, field, form, need, number, nums

SPEC = form(
    "多阶轴实体",
    "从 Z 轴零点向上依次排列轴段。直径变化形成真实轴肩，孔径 0 表示实心。",
    field(
        "steps",
        "直径 D、长度 L · mm",
        "json",
        [{"D": 24, "L": 24}, {"D": 38, "L": 8}, {"D": 30, "L": 32}],
    ),
    number("hole", "贯穿中心孔直径 mm", 10, 0),
)


def boolean(a, b, action="cut"):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse

    op = {
        "cut": BRepAlgoAPI_Cut,
        "fuse": BRepAlgoAPI_Fuse,
        "common": BRepAlgoAPI_Common,
    }[action](a, b)
    need(op.IsDone(), "几何运算失败，检查重叠和薄壁")
    return op.Shape()


def volume(shape):
    from ..cad_kernel import BRepGProp, GProp_GProps

    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props, True, False, False)
    return props.Mass()


def stable_nominal_step(path):
    """Normalize only OCCT writer metadata on a newly generated lab solid.

    Use a fixed epoch for the export header. Run time belongs in the job record.
    Never apply this to an imported file or an assembly with named products.
    """
    raw = path.read_bytes()
    raw = re.sub(
        rb"(FILE_NAME\('Open CASCADE Shape Model',)'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d'",
        rb"\g<1>'1970-01-01T00:00:00'",
        raw,
        count=1,
    )
    # Match the duplicate OCCT-generated product ID and name together. Keep
    # geometry, other entities, and any distinct authored product names intact.
    raw = re.sub(
        rb"(= PRODUCT\()'(Open CASCADE STEP translator [\d.]+ \d+)',(\s*)'\2',",
        rb"\g<1>'FrameTrace nominal solid',\g<3>'FrameTrace nominal solid',",
        raw,
        count=1,
    )
    path.write_bytes(raw)
    return raw


def deliver(ctx, shape, expected, name, n=1, preview=True):
    from .. import cad_kernel as k

    path = ctx.out / (name + ".step")
    w = k.STEPControl_Writer()
    printers = [
        (p, p.GetTraceLevel()) for p in k.Message.DefaultMessenger_s().Printers()
    ]
    try:
        for p, lvl in printers:
            if lvl.value < k.Message_Warning.value:
                p.SetTraceLevel(k.Message_Warning)
        need(
            w.Transfer(shape, k.STEPControl_AsIs) == k.IFSelect_RetDone
            and w.Write(str(path)) == k.IFSelect_RetDone,
            "STEP 写入失败",
        )
    finally:
        for p, lvl in printers:
            p.SetTraceLevel(lvl)
    if name == "part" and n == 1:
        stable_nominal_step(path)
    reader = k.STEPControl_Reader()
    need(
        reader.ReadFile(str(path)) == k.IFSelect_RetDone and reader.TransferRoots() > 0,
        "STEP 读回失败",
    )
    sh = reader.OneShape()
    exp = k.TopExp_Explorer(sh, k.TopAbs_SOLID)
    count = 0
    while exp.More():
        count += 1
        exp.Next()
    vol = volume(sh)
    need(
        k.BRepCheck_Analyzer(sh).IsValid()
        and count == n
        and abs(vol - expected) <= max(1e-7, expected * 1e-7),
        "STEP 数量、几何或独立体积复算不符",
    )
    report = {
        "solids": count,
        "volume_mm3": vol,
        "nominal_mm3": expected,
        "bounds_mm": k._bounds(sh),
        "step_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "manufacturing_approved": False,
    }
    if preview:
        report["mesh"] = k.write_mesh(sh, ctx.out / (name + ".glb"), {"kind": name})
    dump(ctx, name + ".json", report)
    return report


def run(ctx, d):
    from ..cad_kernel import _cyl

    sections = d["steps"]
    h = nums(d["hole"], 0)
    need(type(sections) == list and 1 <= len(sections) <= 12, "可定义 1–12 个轴段")
    z = 0
    shape = None
    v = 0
    rows = []
    with cad._LOCK:
        for i, r in enumerate(sections):
            need(type(r) == dict and set(r) == {"D", "L"})
            a, b = nums(r["D"]), nums(r["L"])
            need(a - h >= 0.2 and z + b <= 5000, "壁厚不足 0.1 mm 或总长超过 5 m")
            obj = _cyl(0, 0, z, a / 2, b)
            shape = obj if shape is None else boolean(shape, obj, "fuse")
            rows.append({"轴段": i + 1, "起点 mm": z, "终点 mm": z + b, "外径 mm": a})
            z += b
            v += pi * (a * a - h * h) * b / 4
        if h:
            shape = boolean(shape, _cyl(0, 0, -1, h / 2, z + 2))
        data = deliver(ctx, shape, v, "shaft")
        dump(ctx, "sections.json", d)
    return {
        "summary": f"多阶轴 · 全长 {z:g} mm · STEP 读回 1 个实体",
        "rows": rows,
        "data": data,
        "warnings": ["仅核验数学实体、体积和边界，不含加工倒角、配合和公差认定。"],
    }
