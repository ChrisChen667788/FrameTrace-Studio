import hashlib
import json
import math
import shutil
import struct
import subprocess
from pathlib import Path

from .v200 import dump, field, form, need, number, nums

SPEC = form(
    "模型来件盘点",
    "核查上传 GLB，留空则读取本版生成的 GLB。报告局部坐标，不把生成模型、未确认尺度或变换后的边界标作实测。",
    field("model", "本地 GLB · 可选", "file", None, accept=".glb", required=False),
    field(
        "source",
        "来源",
        "select",
        "待确认",
        options=["待确认", "已核尺度", "Tripo 毛坯"],
    ),
    number("unit", "独立核定的每坐标单位毫米数", 1000, 0.0001, 1000000),
    field("basis", "量测依据，核定尺寸时必须填写", "text", ""),
)


def unpack(b):
    need(28 <= len(b) <= 32_000_000, "仅支持 32 MB 内 GLB")
    magic, version, size, j, t = struct.unpack_from("<4s4I", b)
    need(
        magic == b"glTF"
        and version == 2
        and size == len(b)
        and t == 0x4E4F534A
        and 2 <= j <= 2_000_000
        and j % 4 == 0
        and j + 28 <= size,
        "文件头或 JSON 长度无效",
    )
    obj = json.loads(b[20 : 20 + j])
    size_bin, kind = struct.unpack_from("<I4s", b, 20 + j)
    need(
        kind == b"BIN\0"
        and 28 + j + size_bin == size
        and obj["asset"]["version"] == "2.0",
        "缺少标准 glTF 2.0 数据块",
    )
    return obj, memoryview(b)[28 + j :]


# Optional offline adapter, using the client lockfile. Only the bounded vertex
# stream crosses stdin. Do not load any GLB-provided paths or external buffers.
_DECODER = (
    Path(__file__).resolve().parents[2]
    / "client/node_modules/meshoptimizer/meshopt_decoder.js"
)
_SCRIPT = """
const [modulePath, count, stride, filter] = process.argv.slice(1);
const decoder = require(modulePath);
decoder.ready.then(() => {
  const source = require("node:fs").readFileSync(0);
  const target = Buffer.alloc(Number(count) * Number(stride));
  decoder.decodeGltfBuffer(target, Number(count), Number(stride), source, "ATTRIBUTES", filter);
  process.stdout.write(target);
}).catch(() => {process.exitCode=1});
"""


class DecoderUnavailable(ValueError):
    pass


def _positions(src, extension, count, stride, output_size):
    start = extension.get("byteOffset", 0)
    length = extension["byteLength"]
    filt = extension.get("filter", "NONE")
    need(
        extension["buffer"] == 0
        and type(start) is int
        and type(length) is int
        and start >= 0
        and 0 < length <= len(src) - start
        and extension["mode"] == "ATTRIBUTES"
        and filt in ("NONE", "EXPONENTIAL")
        and extension["count"] == count
        and extension["byteStride"] == stride
        and stride % 4 == 0
        and output_size == count * stride,
        "压缩位置流布局无效",
    )
    node = shutil.which("node")
    if not node or not _DECODER.is_file():
        raise DecoderUnavailable(
            "当前离线环境缺少 Node.js 或客户端 meshoptimizer，请改用未压缩 GLB。"
        )
    try:
        task = subprocess.run(
            [node, "-e", _SCRIPT, str(_DECODER), str(count), str(stride), filt],
            input=src[start : start + length].tobytes(),
            capture_output=True,
            timeout=6,
            check=True,
            env={},
        )
    except (subprocess.SubprocessError, OSError) as exc:
        raise DecoderUnavailable(
            "压缩位置流解码失败。请核对模型及本地解码器，或改用未压缩 GLB。"
        ) from exc
    need(len(task.stdout) == output_size, "解压位置流长度不符")
    return task.stdout


def inventory(raw, scale):
    obj, buf = unpack(raw)
    refs = sum(
        1
        for k in ("images", "buffers")
        for it in obj.get(k, [])
        if "uri" in it and not str(it["uri"]).startswith("data:")
    )
    need(
        len(obj.get("meshes", [])) <= 200
        and len(obj["buffers"]) >= 1
        and "uri" not in obj["buffers"][0]
    )
    rows = []
    seen = set()
    total = 0
    decoded = {}
    decoded_bytes = 0
    for i, m in enumerate(obj["meshes"]):
        for p in m["primitives"]:
            aid = p["attributes"]["POSITION"]
            need(type(aid) == int and aid >= 0)
            if (i, aid) in seen:
                continue
            seen.add((i, aid))
            a = obj["accessors"][aid]
            need(
                a["type"] == "VEC3"
                and a["componentType"] == 5126
                and "sparse" not in a
                and a["bufferView"] >= 0,
                "仅支持常规浮点位置",
            )
            v = obj["bufferViews"][a["bufferView"]]
            stride = v.get("byteStride", 12)
            n = a["count"]
            total += n
            need(
                type(n) is int
                and 0 < n
                and total <= 500_000
                and type(stride) is int
                and 12 <= stride <= 252,
                "不支持该模型的顶点布局或数量",
            )
            offset = v.get("byteOffset", 0)
            start = a.get("byteOffset", 0)
            raw_view = buf
            ext = v.get("extensions", {}).get("EXT_meshopt_compression")
            if ext is None:
                need(v["buffer"] == 0)
            else:
                index = a["bufferView"]
                length = v["byteLength"]
                need(
                    type(length) is int
                    and length > 0
                    and type(v["buffer"]) is int
                    and 0 <= v["buffer"] < len(obj["buffers"])
                )
                need(
                    type(offset) is int
                    and offset >= 0
                    and offset + length <= obj["buffers"][v["buffer"]]["byteLength"]
                )
                if index not in decoded:
                    decoded_bytes += length
                    need(
                        len(decoded) < 16 and decoded_bytes <= 32000000,
                        "压缩位置流超限",
                    )
                    decoded[index] = _positions(buf, ext, n, stride, length)
                raw_view = decoded[index]
                offset = 0
            need(
                min(offset, start) >= 0
                and start + (n - 1) * stride + 12 <= v["byteLength"]
                and offset + v["byteLength"] <= len(raw_view)
            )
            lo = [math.inf] * 3
            hi = [-math.inf] * 3
            for u in range(n):
                for k, x in enumerate(
                    struct.unpack_from("<3f", raw_view, offset + start + stride * u)
                ):
                    need(math.isfinite(x), "坐标包含无效值")
                    lo[k] = min(lo[k], x)
                    hi[k] = max(hi[k], x)
            size = [round((b - a) * scale, 6) for a, b in zip(lo, hi)] if scale else []
            rows.append(
                {
                    "网格": i,
                    "位置组": aid,
                    "顶点": n,
                    "局部包围尺寸 mm": " × ".join(map(str, size)) if size else "未核准",
                }
            )
    need(rows, "模型没有可读位置")
    return {
        "vertex_count": total,
        "meshopt_views": len(decoded),
        "rows": rows,
        "external_refs": refs,
        "nodes": len(obj.get("nodes", [])),
        "transformed": sum(
            any(k in o for k in ("matrix", "translation", "rotation", "scale"))
            for o in obj.get("nodes", [])
        ),
    }


def run(ctx, d):
    b = d.get("model")
    if not b:
        p = ctx.root / "model.glb"
        need(
            p.is_file() and not p.is_symlink() and p.stat().st_size <= 32_000_000,
            "请先生成模型或上传 GLB",
        )
        b = p.read_bytes()
    source = d["source"]
    need(source in ("已核尺度", "待确认", "Tripo 毛坯"))
    scale = None
    if source == "已核尺度":
        need(bool(d["basis"].strip()), "请填写独立量测依据")
        scale = nums(d["unit"], 0.0001, 1000000)
    try:
        info = inventory(b, scale)
    except DecoderUnavailable:
        raise
    except (
        KeyError,
        IndexError,
        TypeError,
        ValueError,
        struct.error,
        RecursionError,
        AttributeError,
        OverflowError,
    ) as e:
        raise ValueError("GLB 数据无效或布局超出支持范围") from e
    info.update(
        sha256=hashlib.sha256(b).hexdigest(),
        source=source,
        basis=d["basis"],
        scale=scale,
    )
    dump(ctx, "inventory.json", info)
    return {
        "summary": f"{info['vertex_count']} 个顶点 · {info['nodes']} 个节点 · {info['external_refs']} 个外链",
        "data": info,
        "rows": info["rows"],
        "warnings": (["外部资源未读取，需人工重连"] if info["external_refs"] else [])
        + (["仅可作为视觉参考"] if not scale else [])
        + ["坐标为位置组局部值，不含场景变换。"],
    }
