from ..production import *
from .n017 import previous
from .n035 import measured, inspect
from .v204 import boolean, deliver
from ..geometry_next.drawing import validate
from .. import cad

SPEC = spec(
    "轮廓实体与孔底复算",
    "按已签认外轮廓拉伸，通过布尔切除通孔与盲孔，按独立面积公式复算体积并重新读取 STEP。",
    kind="cad",
)


def source(ctx):
    a, b = previous(ctx, "x201"), previous(ctx, "x202")
    need(
        b["approved"] is True
        and b["candidate"] == a["id"]
        and digest(ctx.file("x201", "source.dxf")) == a["source_sha256"],
        "未签认或签认已过期",
    )
    return a["model"], b


def run(ctx, d):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    from .. import cad_kernel as k

    r, b = source(ctx)
    p, h, t = r["outline"], r["features"], r["header"]["thickness"]
    area = validate(p, h)
    xs, ys = zip(*p)
    bounds = [min(xs), min(ys), 0, max(xs), max(ys), t]
    with cad._LOCK:
        poly = BRepBuilderAPI_MakePolygon()
        for x, y in p:
            poly.Add(gp_Pnt(x, y, 0))
        poly.Close()
        face = BRepBuilderAPI_MakeFace(poly.Wire())
        need(face.IsDone(), "面生成失败")
        shape = BRepPrimAPI_MakePrism(face.Face(), gp_Vec(0, 0, t)).Shape()
        vol = area * t
        for f in h:
            z = f["z"] or -1
            shape = boolean(shape, k._cyl(f["x"], f["y"], z, f["d"] / 2, t - z + 1))
            vol -= math.pi * f["d"] ** 2 / 4 * f["depth"]
        report = deliver(ctx, shape, vol, "profile")
        obs, box = measured(ctx.out / "profile.step")
        rows, error, ok = inspect(dict(features=h, bounds=bounds), obs, box, 0.0001)
        need(ok, "独立孔位或边界回读不符")
    out = dict(
        report=report,
        approval=b["id"],
        measurements=rows,
        bounds_error_mm=error,
        unit="mm",
        model=r,
        generator="prism-cut/1.0",
        mesh_sha256=digest(ctx.out / "profile.glb"),
        manufacturing_approved=False,
    )
    out["id"] = fingerprint(out)
    dump(ctx, "profile-proof.json", out)
    return result(
        f"{len(h)} 孔 · {vol:.4f} mm³ · 复算一致",
        [dict(孔=r["id"], 最大偏差=max(r["delta"].values())) for r in rows],
        ["标注配合仅记录，未换算公差带。禁止投产。"],
        **out,
    )
