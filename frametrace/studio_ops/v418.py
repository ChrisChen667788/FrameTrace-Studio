from .v400 import spec, field, require, report, source
import zipfile, json, hashlib
from ..package import digest
from .. import media

SPEC = spec(
    "内部课程归档",
    "本版成片、插播播放器、题册可组成教师内部归档包。必须先生成插播播放器与复课题库。",
    field("source", "附可重建原工程（含内部输入）", False, "bool"),
)
REQUIRED = {
    "movie.mp4",
    "captions.vtt",
    "index.html",
    "extra.mp4",
    "teacher/quiz.json",
    "teacher/answers.html",
    "student.html",
}


def archive(dest, files, meta):
    require(
        set(files) == REQUIRED | ({"source/bundle.zip"} if meta["source"] else set()),
        "文件与承诺范围不符",
    )
    require(
        sum(f.stat().st_size for f in files.values()) <= 38 * 1024**2 - 8192,
        "总归档限 38 MiB，可不附源工程或减少片长",
    )
    index = json.dumps(
        dict(
            format="FT-course-4",
            files={name: digest(p) for name, p in files.items()},
            **meta,
        ),
        sort_keys=True,
    ).encode()
    with zipfile.ZipFile(dest, "w") as z:
        for name, p in files.items():
            z.write(p, name)
        z.writestr("manifest.json", index)
    return hashlib.sha256(index).hexdigest()


def original(ctx):
    path = ctx.root / "bundle.zip"
    require(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_size <= 38 * 1024**2 - 8192,
        "源工程缺失或过大",
    )
    raw = (ctx.root / "sha256.json").read_bytes()
    table = json.loads(raw)
    with zipfile.ZipFile(path) as z:
        require(
            len(z.infolist()) == len(table) + 1
            and set(z.namelist()) == set(table) | {"sha256.json"}
            and sum(i.file_size for i in z.infolist()) <= 160 * 1024**2
            and z.read("sha256.json") == raw,
            "原始工程清单已变动",
        )
        require(
            {"project.json", "rebuild.py", "frametrace/media.py", "requirements.txt"}
            <= set(table),
            "原包缺少重建必需项",
        )
        for name, h in table.items():
            require(hashlib.sha256(z.read(name)).hexdigest() == h, "原工程内容不一致")
    return path


def run(ctx, d):
    player = ctx.latest("v416")
    quiz = ctx.latest("v417")
    require(player and quiz, "请先生成本版插播播放器和复课题库")
    r = report(ctx)
    require(player["data"]["source"] == r["sha256"], "主片已变化，请重新生成播放器")
    files = {
        "movie.mp4": source(ctx),
        "captions.vtt": source(ctx, "captions.vtt"),
        "index.html": ctx.file("v416", "index.html"),
        "extra.mp4": ctx.file("v416", "extra.mp4"),
        "teacher/quiz.json": ctx.file("v417", "quiz.json"),
        "teacher/answers.html": ctx.file("v417", "teacher.html"),
        "student.html": ctx.file("v417", "student.html"),
    }
    require(
        media._key(json.loads(files["teacher/quiz.json"].read_bytes()))
        == quiz["data"]["key"]
        and digest(files["extra.mp4"]) == player["data"]["sha256"],
        "题库或附片已变化",
    )
    if d["source"]:
        files["source/bundle.zip"] = original(ctx)
    meta = dict(
        source=d["source"], revision=ctx.v, main=r["sha256"], quiz=quiz["data"]["key"]
    )
    signature = archive(ctx.out / "course.zip", files, meta)
    (ctx.out / "manifest.sha256").write_text(signature + "\n")
    return dict(
        summary=f"内部档案 · {len(files)} 件",
        rows=[{"文件": k, "字节数": p.stat().st_size} for k, p in files.items()],
        data=dict(manifest=signature, **meta),
        warnings=[
            "含教师答案、原文及可能存在的重建源码，不能直接发给学员。请将清单摘要独立传递。"
        ],
    )
