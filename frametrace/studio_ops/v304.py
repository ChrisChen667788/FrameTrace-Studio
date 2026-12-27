import json
import struct

from .v300 import choice, digest, dump, file, spec, vec

SPEC = spec(
    "网格来源与外链",
    "只盘点 glTF 2 清单，不解码上传的网格、不访问外链。不上传则检查本版 GLB。外来资产不作为工程实测依据。",
    file("model", "本地模型（可选）", ".glb,.gltf", False),
    choice(
        "source", "上传件来源", "未知", "厂家模型", "Tripo 毛坯", "已核验比例的参考模型"
    ),
)


def inspect(raw):
    try:
        if raw.startswith(b"glTF"):
            magic, v, total, n, tag = struct.unpack_from("<4sIII4s", raw)
            if not (
                tag == b"JSON"
                and 0 < n <= len(raw) - 20
                and v == 2
                and total == len(raw)
            ):
                raise ValueError()
            raw = raw[20 : 20 + n]
        if len(raw) > 5000000:
            raise ValueError()
        doc = json.loads(raw)
        if doc["asset"]["version"] != "2.0" or not doc["meshes"]:
            raise ValueError()
        refs = []
        for family in ["images", "buffers"]:
            for i, x in enumerate(doc.get(family, [])):
                u = x.get("uri")
                if u and not u.startswith("data:"):
                    refs.append(f"{family}[{i}]")
        boxes = {}
        for m in doc["meshes"]:
            for prim in m["primitives"]:
                idx = prim["attributes"]["POSITION"]
                if type(idx) != int or idx < 0:
                    raise ValueError()
                a = doc["accessors"][idx]
                if a["type"] != "VEC3" or type(a["count"]) != int or a["count"] <= 0:
                    raise ValueError()
                low, high = vec(a["min"]), vec(a["max"])
                if any(x > y for x, y in zip(low, high)):
                    raise ValueError()
                boxes[idx] = (low, high, a["count"])
        if not boxes:
            raise ValueError()
        return dict(
            external=refs,
            meshes=len(doc["meshes"]),
            nodes=len(doc.get("nodes", [])),
            vertices=sum(a[2] for a in boxes.values()),
            bounds=list(boxes.values()),
            transformed=sum(
                any(k in x for k in ["matrix", "scale", "rotation", "translation"])
                for x in doc.get("nodes", [])
            ),
        )
    except (
        TypeError,
        KeyError,
        ValueError,
        struct.error,
        AttributeError,
        IndexError,
        RecursionError,
    ) as ex:
        raise ValueError("需要有位置上下界的完整 glTF 2 模型清单") from ex


def run(ctx, d):
    local = not d["model"]
    if local:
        path = ctx.root / "model.glb"
        if not ctx.report or not path.is_file():
            raise ValueError("请先生成本版网格，或上传 glTF 2 文件")
        raw = path.read_bytes()
        if not ctx.report["passed"] or ctx.report["sha256"]["model.glb"] != digest(raw):
            raise ValueError("本版网格与检查回执不一致")
    else:
        raw = d["model"]
    info = inspect(raw)
    info.update(
        sha256=digest(raw),
        source="本机生成" if local else d["source"],
        unit="米" if local else "清单原值，比例待核",
        measured=False,
    )
    notes = [] if local else ["上传件未核实轴心与真实比例，不能作为实测依据"]
    if info["external"]:
        notes.append(f"存在 {len(info['external'])} 个外链，须另行核对文件")
    if info["transformed"]:
        notes.append("节点带局部变换，边界不能直接作为整机尺寸")
    dump(ctx.out, "inventory.json", info)
    return dict(
        summary=f"{info['meshes']} 个网格 · {info['vertices']} 顶点 · {info['unit']}",
        warnings=notes,
        data=info,
        rows=[
            {
                "节点数": info["nodes"],
                "带变换的节点": info["transformed"],
                "外链接口": ", ".join(info["external"]) or "无",
            }
        ],
    )
