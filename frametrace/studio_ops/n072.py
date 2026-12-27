from .n071 import *

SPEC = spec(
    "课程异目录复开检查",
    "将本地课程复制到新目录，核验逐项摘要、附片、时长、学员隔离及制作依赖。只读验证，不执行包中程序。",
    kind="film",
)


def validate(z, meta):
    expected = set(meta["files"]) | {"manifest.json"}
    need(
        set(z.namelist()) == expected
        and len(z.namelist()) == len(expected)
        and json.loads(z.read("manifest.json")) == meta,
        "清单不匹配",
    )
    if meta["role"] == "学员":
        need(
            expected == {"player.zip", "practice.html", "manifest.json"},
            "学员包夹带额外材料",
        )
    for k, h in meta["files"].items():
        need(hashlib.sha256(z.read(k)).hexdigest() == h, "课程文件摘要不符")


def run(ctx, d):
    data = latest(ctx, "n071")
    meta = data["manifest"]
    doc = lesson(ctx)
    need(
        data["sha256"] == digest(ctx.file("n071", "course.zip"))
        and meta["main"] == doc["main"]
        and meta["files"]["player.zip"] == latest(ctx, "n070")["sha256"]
        and latest(ctx, "n070")["source"] == fingerprint(doc),
        "课程版本不符",
    )
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        p = Path(t) / "relocated.zip"
        shutil.copyfile(ctx.file("n071", "course.zip"), p)
        with zipfile.ZipFile(p) as z:
            validate(z, meta)
            with zipfile.ZipFile(io.BytesIO(z.read("player.zip"))) as pl:
                names = {"movie.mp4", "index.html", "captions.vtt", "map.json"} | (
                    {"extra.mp4", "extra.vtt"} if not meta["missing"] else set()
                )
                need(set(pl.namelist()) == names, "播放器文件不符")
                for k, n, h in [
                    ("movie.mp4", doc["frames"], doc["main"]),
                    ("extra.mp4", doc["length"], doc["sha256"]),
                ]:
                    if k not in names:
                        continue
                    path = Path(t) / k
                    path.write_bytes(pl.read(k))
                    need(digest(path) == h, "片源已变化")
                    verify(path, n, ctx.report["width"])
            if "source.zip" in meta["files"]:
                need(
                    digest(v418.original(ctx)) == meta["files"]["source.zip"],
                    "源工程变化",
                )
    report = dict(
        decoded=True,
        missing=meta["missing"],
        source_present="source.zip" in meta["files"],
        rebuilt=False,
        other_machine=False,
        course=data["sha256"],
    )
    dump(ctx, "reopen.json", report)
    return result(
        "异目录媒体回读完成",
        warnings=["未在异机执行工程或人工验收"] + meta["missing"],
        **report,
    )
