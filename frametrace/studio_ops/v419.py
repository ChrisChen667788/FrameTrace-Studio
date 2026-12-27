from .v400 import spec, field, require, clean, dump
from .v418 import REQUIRED
from .. import media
import zipfile, json, hashlib, io, stat

SPEC = spec(
    "接收方分层验包",
    "仅只读核验镜证 4.18 课程包，须填写来源可信且另行保存的清单 SHA-256。不会解包或运行代码。",
    field("package", "内部课程归档包", None, "file", required=True, accept=".zip"),
    field(
        "manifest",
        "独立清单 SHA-256",
        "",
        "text",
        from_op="v418",
        from_key="data.manifest",
    ),
)


def verify(z, expected):
    info = z.infolist()
    names = {i.filename for i in info}
    require(
        len(info) == len(names)
        and names <= REQUIRED | {"source/bundle.zip", "manifest.json"}
        and "manifest.json" in names,
        "重复、未知或缺少清单条目",
    )
    require(
        all(
            not i.is_dir()
            and i.compress_type in [0, 8]
            and not stat.S_ISLNK(i.external_attr >> 16)
            and not i.flag_bits & 1
            for i in info
        )
        and sum(i.file_size for i in info) <= 38 * 1024**2
        and z.getinfo("manifest.json").file_size < 8192,
        "拒绝链接、加密项或超量文件",
    )
    raw = z.read("manifest.json")
    require(hashlib.sha256(raw).hexdigest() == expected, "独立摘要不匹配")
    m = json.loads(raw)
    require(
        isinstance(m, dict)
        and m.get("format") == "FT-course-4"
        and type(m.get("source")) == bool
        and isinstance(m.get("files"), dict),
        "清单格式无效",
    )
    declared = m["files"]
    require(
        set(declared) == REQUIRED | ({"source/bundle.zip"} if m["source"] else set())
        and names <= set(declared) | {"manifest.json"}
        and m.get("main") == declared["movie.mp4"],
        "声明不符合交付范围",
    )
    status = {}
    for name, sig in declared.items():
        if name not in names:
            status[name] = "缺失"
            continue
        with z.open(name) as f:
            actual = hashlib.file_digest(f, "sha256").hexdigest()
        status[name] = "一致" if actual == sig else "变化"
    if status["teacher/quiz.json"] == "一致":
        require(z.getinfo("teacher/quiz.json").file_size <= 2 * 1024**2, "题库过大")
        if media._key(json.loads(z.read("teacher/quiz.json"))) != m.get("quiz"):
            status["teacher/quiz.json"] = "过版"
    return dict(
        main=status["movie.mp4"] == "一致",
        complete=all(t == "一致" for t in status.values()),
        source="未承诺" if not m["source"] else status["source/bundle.zip"],
        status=status,
    )


def run(ctx, d):
    data = d["package"]
    require(
        isinstance(data, bytes) and 0 < len(data) <= 40 * 1024**2, "接收限制 40 MiB"
    )
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            r = verify(z, clean(d["manifest"], 64).lower())
    except (
        zipfile.BadZipFile,
        UnicodeError,
        EOFError,
        RuntimeError,
        json.JSONDecodeError,
    ):
        raise ValueError("归档损坏或不可读") from None
    dump(ctx, "receipt.json", r)
    return dict(
        summary=("整包一致" if r["complete"] else "整包不完整")
        + " · 主片"
        + ("一致" if r["main"] else "异常")
        + " · 源工程"
        + r["source"],
        data=r,
        rows=[{"项目": k, "状态": v} for k, v in r["status"].items()],
        warnings=["只核对清单和字节，不代表跨机播放、实际源码复建或客户签署。"],
    )
