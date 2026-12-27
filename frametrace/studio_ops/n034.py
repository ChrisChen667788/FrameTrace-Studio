from ..production import *

import struct
from .. import cad
from .n017 import previous, sha
from .n032 import chain
from .v204 import deliver, boolean

SPEC = spec(
    "实体构造与正交剖切",
    "由参数树重建 STEP，再从回读实体生成 GLB 和正投影剖切图。展示网格不可作为量具。",
    num("section", "截面 Z / 全高 %", 50, 0, 100),
    text("select", "高亮特征代号，留空全部", ""),
)


def recipe(ctx):
    r = previous(ctx, "n033")
    if r["signature"]:
        a = previous(ctx, "n032")
        need(
            a["id"] == r["signature"] and chain(ctx)[2]["id"] == a["review"],
            "签认已过期",
        )
    return r


def read_glb(raw):
    magic, v, total, l, tag = struct.unpack_from("<4sIII4s", raw)
    need(
        (magic, v, total, tag) == (b"glTF", 2, len(raw), b"JSON")
        and raw[24 + l : 28 + l] == b"BIN\x00",
        "GLB 格式错误",
    )
    g = json.loads(raw[20 : 20 + l])
    b = raw[28 + l :]
    need(g["buffers"] == [{"byteLength": len(b)}], "存在外部缓冲")
    return g, b


def write_glb(path, g, b):
    g["buffers"] = [dict(byteLength=len(b))]
    a = compact(g).encode()
    a += b" " * (-len(a) % 4)
    raw = (
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(a) + len(b), len(a), b"JSON")
        + a
        + struct.pack("<I4s", len(b), b"BIN\x00")
        + b
    )
    path.write_bytes(raw)
    read_glb(raw)


def build(ctx, r):
    from ..cad_kernel import _cyl, BRepPrimAPI_MakeBox, gp_Pnt

    _, _, _, x, y, t = r["bounds"]
    shape = None
    vol = 0
    if all(q["internal"] for q in r["features"]):
        shape = BRepPrimAPI_MakeBox(gp_Pnt(-x, -y, 0), 2 * x, 2 * y, t).Shape()
        vol = 4 * x * y * t
    for u in r["features"]:
        z = u["z"]
        h = u["depth"]
        radius = u["d"] / 2
        cut = u["internal"]
        offset = int(cut and z == 0)
        feature = _cyl(u["x"], u["y"], z - offset, radius, h + offset + int(cut))
        shape = (
            feature
            if shape is None
            else boolean(shape, feature, "cut" if cut else "fuse")
        )
        vol += math.pi * radius**2 * h * (-1 if cut else 1)
    return deliver(ctx, shape, vol, "part")


def run(ctx, d):
    r = recipe(ctx)
    key = d["select"].strip()
    need(not key or key in {a["id"] for a in r["features"]}, "未找到选中特征")
    with cad._LOCK:
        rep = build(ctx, r)
    glb = (ctx.out / "part.glb").read_bytes()
    g, b = read_glb(glb)
    positions = g["accessors"][0]
    err = max(
        abs(u * 1000 - v)
        for u, v in zip(positions["min"] + positions["max"], r["bounds"])
    )
    need(err <= 0.021 and len(g["nodes"]) == 1, "轻量模型比例不一致")
    _, _, _, x, y, t = r["bounds"]
    z = t * real(d["section"], 0, 100) / 100
    rect = all(a["internal"] for a in r["features"])
    s = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{-1.1 * x} {-1.1 * y} {2.2 * x} {2.2 * y}"><g transform="scale(1 -1)">'
    if rect:
        s += (
            f'<rect x="{-x}" y="{-y}" width="{2 * x}" height="{2 * y}" fill="#8495ac"/>'
        )
    for a in r["features"]:
        if a["z"] <= z <= a["z"] + a["depth"]:
            fill = "#0c1724" if a["internal"] else "#8495ac"
            stroke = "#ff7217" if key == a["id"] else "#bac5d5"
            s += f'<circle id="{a["id"]}" cx="{a["x"]}" cy="{a["y"]}" r="{a["d"] / 2}" fill="{fill}" stroke="{stroke}" stroke-width="{x / 100}"/>'
    (ctx.out / "slice.svg").write_text(s + "</g></svg>")
    return result(
        f"1 个实体 · {rep['mesh']['triangles']} 面 · 截面 Z={z:g} mm",
        warnings=["仅用 STEP 回读几何，GLB 用于预览"],
        recipe=r["id"],
        report=rep,
        mesh=sha(glb),
        mesh_bounds_error_mm=err,
    )
