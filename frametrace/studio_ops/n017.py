from ..production import *

"""Non-executing receipt inventory for local production."""
import io, zipfile, stat, unicodedata
from pathlib import PurePosixPath
from .v101 import examine
from .v304 import inspect

SPEC = spec(
    "跨盘收件清点",
    "选择资料包或一个文件。仅读取成员，不展开目录、不执行脚本。零字节只登记为缺件。",
    upload(
        "source",
        "可信文件或 ZIP",
        ".zip,.docx,.pptx,.xlsx,.step,.stp,.glb,.blend,.pdf,.md,.txt,.png,.jpg,.mp4,.wav",
    ),
    text("volume", "介质别名", "资料盘"),
)


def slug(x):
    x = expect(x, 80)
    need(
        re.fullmatch(r"[\w.·() -]+", x) and x not in (".", ".."),
        "代号不能带路径或控制符",
    )
    return x


def previous(ctx, k):
    p = ctx.latest(k)
    need(p and isinstance(p.get("data"), dict), "先完成同一修订的 " + k)
    return p["data"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def members(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            need(
                0 < len(z.infolist()) <= 256
                and sum(i.file_size for i in z.infolist()) <= 64 * 1024**2,
                "归档最多 256 项，展开不得超过 64 MiB",
            )
            seen = set()
            for i in z.infolist():
                n = unicodedata.normalize("NFC", i.filename)
                need(
                    n
                    and len(n) <= 256
                    and not n.startswith("/")
                    and not re.search(r"[:\\\x00-\x1f]", n)
                    and ".." not in PurePosixPath(n).parts
                    and not stat.S_ISLNK(i.external_attr >> 16)
                    and not i.flag_bits & 1,
                    "请移除异常路径、链接或加密项",
                )
                if i.is_dir():
                    continue
                name = str(PurePosixPath(n))
                need(
                    name.casefold() not in seen and i.file_size <= 40 * 1024**2,
                    "重名或单件超限",
                )
                seen.add(name.casefold())
                yield name, z.read(i)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as exc:
        raise ValueError("文件包损坏或压缩方式不支持") from exc


def inventory(raw, name):
    need(raw, "请选择有内容的收件包")
    records = []
    items = (
        members(raw)
        if name.lower().endswith((".zip", ".pptx", ".docx", ".xlsx"))
        else [(slug(Path(name).name), raw)]
    )
    for n, b in items:
        ext = Path(n).suffix.lower()
        meta = {}
        if not b or ext == ".icloud":
            mode = "待重连"
        elif ext in (
            ".py",
            ".js",
            ".sh",
            ".exe",
            ".command",
            ".bat",
            ".dll",
            ".dylib",
            ".blend",
        ):
            mode = "隔离"
        elif ext in (
            ".txt",
            ".md",
            ".pdf",
            ".wav",
            ".mp4",
            ".jpg",
            ".jpeg",
            ".png",
            ".step",
            ".stp",
            ".glb",
        ):
            try:
                meta = examine(b, n)["features"]
                if ext == ".glb":
                    meta = inspect(b)
                mode = (
                    "批注"
                    if ext in (".wav", ".mp4", ".png", ".jpg", ".jpeg")
                    else "核稿"
                    if ext in (".pdf", ".txt", ".md")
                    else "比例待核"
                )
            except (ValueError, UnicodeError, KeyError):
                mode = "格式待核"
        else:
            mode = "仅清单"
        records.append(
            dict(
                key=n,
                sha256=sha(b) if mode != "待重连" else None,
                size=len(b),
                mode=mode,
                metadata=meta,
            )
        )
    return seq(records, 256)


def run(ctx, d):
    r = inventory(d["source"], d["source_name"])
    by = {}
    for item in r:
        h = item["sha256"]
        item["duplicate"] = by.setdefault(h, item["key"]) if h and h in by else None
        if h:
            by.setdefault(h, item["key"])
    from ..intake86 import metadata

    extra = metadata(d["source_name"], d["source"])
    if extra.get("quarantine"):
        for record in r:
            record["mode"] = "隔离"
        extra["warnings"].append("整份文档已隔离，请在原软件审阅并另存清洁副本后重新导入。")
    obj = dict(
        container=extra, alias=slug(d["volume"]), records=r, signature=fingerprint(r)
    )
    dump(ctx, "receipt.json", obj)
    gaps = sum(t["mode"] in ("待重连", "格式待核", "隔离") for t in r)
    return result(
        f"{len(r)} 项 · {gaps} 项待处理",
        [
            {
                "相对名": t["key"],
                "状态": t["mode"],
                "字节": t["size"],
                "同内容": t["duplicate"] or "—",
            }
            for t in r
        ],
        extra.get("warnings", []) + ["仅保存清单，不能替代原件或授权。"],
        **obj,
    )
