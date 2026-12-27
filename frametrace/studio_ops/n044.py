from ..production import *

from .n036 import checked
from .n017 import slug, sha
from .n034 import read_glb, write_glb
import tempfile, zipfile, struct
from .. import cad

SPEC = spec(
    "外观白名单重建",
    "仅输出归一化粗略轮廓 GLB。圆筒或盒体不保留内腔、孔、源文件名与尺寸。仅限获准公开比例的样件。",
    text("engineering", "工程签认人", ""),
    text("visual", "外观签认人", ""),
    text("rights", "许可签认人", ""),
    text("until", "许可有效至 YYYY-MM-DD", ""),
    toggle("consent", "已获公开粗略比例许可，确认生成外观包"),
)


def rebuild(path, r):
    from .. import cad_kernel as k

    _, _, _, x, y, z = r["bounds"]
    scale = 100 / max(2 * x, 2 * y, z)
    w, h, t = [max(5, round(v * scale / 5) * 5) for v in [2 * x, 2 * y, z]]
    with cad._LOCK:
        if all(q["internal"] for q in r["features"]):
            shape = k.BRepPrimAPI_MakeBox(k.gp_Pnt(-w / 2, -h / 2, 0), w, h, t).Shape()
        else:
            shape = k._cyl(0, 0, 0, w / 2, t)
        k.write_mesh(shape, path, {"kind": "Shell"})
    g, b = read_glb(path.read_bytes())
    g["asset"] = {"version": "2.0"}
    # Never ship unused internal materials or application-specific metadata.
    g["materials"] = g["materials"][:2]
    write_glb(path, g, b)
    return sha(path.read_bytes())


def audit(raw, recipe=None):
    """Only byte-for-byte canonical shells are valid, including chunk padding.
    Reconstruct from quantized dimensions when inspecting a standalone artifact.
    During export an independent approved recipe pins the exact intended shape.
    """
    need(type(raw) is bytes and 28 <= len(raw) <= 2_000_000, "外观包长度异常")
    try:
        (n,) = struct.unpack_from("<I", raw, 12)
        need(n % 4 == 0 and n <= 64000 and 28 + n <= len(raw), "JSON 区段异常")
        size, tag = struct.unpack_from("<I4s", raw, 20 + n)
        need(
            tag == b"BIN\x00" and size % 4 == 0 and size == len(raw) - 28 - n,
            "BIN 长度错误或有冗余区段",
        )
        g, b = read_glb(raw)
        need(
            len(b) == size
            and [mat["name"] for mat in g["materials"]] == ["Face", "Edge"],
            "外部材质名称或数量异常",
        )
        tail = 0
        for view in g["bufferViews"]:
            need(
                view["buffer"] == 0
                and view["byteOffset"] == tail
                and view["byteLength"] > 0,
                "缓冲区偏移或大小异常",
            )
            tail += view["byteLength"]
        need(tail == len(b), "BIN 存在未引用数据")
        if recipe is None:
            # Bounding box is only a hint. The comparison below validates every
            # vertex, index, field, type, normal, name, and all additional data.
            pos = g["accessors"][0]
            is_box = pos["count"] == 24
            x, y, z = [real(v, 0, 0.101) for v in pos["max"]]
            w = round(400 * x) * 5
            h = round(400 * y) * 5 if is_box else w
            t = round(200 * z) * 5
            need(max(w, h, t) == 100 and min(w, h, t) >= 5, "不符合批准的量化外形")
            recipe = dict(
                bounds=[-w / 2, -h / 2, 0, w / 2, h / 2, t],
                features=[dict(internal=is_box)],
            )
    except (
        TypeError,
        KeyError,
        IndexError,
        RecursionError,
        struct.error,
        OverflowError,
    ) as error:
        raise ValueError("外观数据结构错误") from error
    with tempfile.TemporaryDirectory() as folder:
        expected = Path(folder) / "shell.glb"
        rebuild(expected, recipe)
        need(raw == expected.read_bytes(), "嵌套字段、材质、布局或几何数据不符合白名单")


def run(ctx, d):
    r, a, b = checked(ctx)
    pending = ctx.latest("n036")
    if pending:
        v = pending["data"]
        need(v["step"] == b["step"] and not v["quarantined"], "实测隔离或检验单过期")
    need(
        d["consent"] and date.fromisoformat(d["until"]) >= date.today(),
        "缺少有效外观许可",
    )
    reviewers = {k: slug(d[k]) for k in ("engineering", "visual", "rights")}
    need(len({v.casefold() for v in reviewers.values()}) == 3, "请分别签认")
    ctx.file("n034", "part.step")
    path = ctx.out / "shell.zip"
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "shell.glb"
        digest = rebuild(f, r)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(f, "shell.glb")
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as z:
        need(
            z.namelist() == ["shell.glb"] and not z.comment and not z.testzip(),
            "包清单异常",
        )
        f = Path(tmp) / "shell.glb"
        f.write_bytes(z.read("shell.glb"))
        raw = f.read_bytes()
        need(sha(raw) == digest, "独立重开失败")
        audit(raw, r)
    return result(
        "外观已重建 · 独立重开一致",
        warnings=["内部记录为本机声明，比例仍可辨识，禁止未经许可发布"],
        step=b["step"],
        until=d["until"],
        reviewers=reviewers,
        shell=digest,
    )
