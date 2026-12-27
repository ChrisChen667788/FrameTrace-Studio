from ..production import *

from .n039 import motion
from .n017 import previous, sha
from .n034 import read_glb, write_glb
from .n036 import checked
import struct

SPEC = spec(
    "装配烘焙与复位",
    "把本版 STEP 回读网格用作重复实例，按世界坐标写入独立动画轨及静态复位 GLB。其他件号仅作占位，不能作为装配验收。",
    toggle("isolate", "仅导出聚焦实例"),
)


def pack(path, raw, items, frames, fps, highlight):
    g, buf = read_glb(raw)
    buf = bytearray(buf)

    def track(values, typ):
        start = len(buf)
        n = len(values[0])
        idx = len(g["bufferViews"])
        for v in values:
            buf.extend(struct.pack("<" + str(n) + "f", *v))
        g["bufferViews"].append(
            dict(buffer=0, byteOffset=start, byteLength=len(buf) - start)
        )
        acc = dict(bufferView=idx, type=typ, count=len(values), componentType=5126)
        if typ == "SCALAR":
            acc.update(min=values[0], max=values[-1])
        g["accessors"].append(acc)
        return len(g["accessors"]) - 1

    g["nodes"] = []
    g["scenes"][0]["nodes"] = list(range(len(items)))
    mat = len(g["materials"])
    g["materials"].append(
        dict(
            pbrMetallicRoughness=dict(
                baseColorFactor=[1, 0.4, 0.04, 1],
                metallicFactor=0.3,
                roughnessFactor=0.36,
            )
        )
    )
    g["meshes"].append(
        dict(primitives=[p | dict(material=mat) for p in g["meshes"][0]["primitives"]])
    )
    if len(frames) > 1:
        ts = track([[j / fps] for j in range(len(frames))], "SCALAR")
        anim = dict(name="Motion", samplers=[], channels=[])
        g["animations"] = [anim]
    for j, x in enumerate(items):
        i = x["id"]
        node = dict(name=i, mesh=int(i == highlight))
        g["nodes"].append(node)
        for key, typ, values in [
            ("translation", "VEC3", [[v / 1000 for v in f[i]["xyz"]] for f in frames]),
            ("rotation", "VEC4", [f[i]["q"] for f in frames]),
        ]:
            node[key] = values[0]
            if len(frames) > 1:
                anim["channels"].append(
                    dict(sampler=len(anim["samplers"]), target=dict(node=j, path=key))
                )
                anim["samplers"].append(
                    dict(input=ts, output=track(values, typ), interpolation="LINEAR")
                )
    write_glb(path, g, bytes(buf))
    h, blob = read_glb(path.read_bytes())
    err = 0
    for anim in h.get("animations", []):
        for ch in anim["channels"]:
            x = ch["target"]
            i = h["nodes"][x["node"]]["name"]
            pos = x["path"] == "translation"
            acc = h["accessors"][anim["samplers"][ch["sampler"]]["output"]]
            start = h["bufferViews"][acc["bufferView"]]["byteOffset"]
            n = 3 if pos else 4
            for j, f in enumerate(frames):
                values = struct.unpack_from("<" + str(n) + "f", blob, start + j * n * 4)
                err = max(
                    err,
                    math.dist(
                        values, [v / 1000 for v in f[i]["xyz"]] if pos else f[i]["q"]
                    ),
                )
    need(err < 0.0001, "轨迹回读超差")
    return err


def run(ctx, d):
    a, b = motion(ctx)
    r, x, _ = checked(ctx)
    raw = ctx.file("n034", "part.glb").read_bytes()
    need(sha(raw) == x["mesh"], "网格版本不一致")
    items = [u for u in a["items"] if not d["isolate"] or u["id"] == a["focus"]]
    err = pack(ctx.out / "animated.glb", raw, items, b["frames"], b["fps"], a["focus"])
    pack(ctx.out / "reset.glb", raw, items, b["frames"][:1], b["fps"], a["focus"])
    out = dict(
        motion=b["id"],
        mesh=x["mesh"],
        fps=b["fps"],
        items=items,
        proxy=True,
        max_abs_error=err,
    )
    dump(ctx, "bindings.json", out)
    return result(
        f"{len(items)} 个实例 · {len(b['frames'])} 帧已回读",
        a["bom"],
        ["重复使用同一网格，非同件实例仅展示姿态"],
        **out,
    )
