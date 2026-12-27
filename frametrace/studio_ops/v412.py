from .v400 import spec, field, require, number, clean, report, dump
from .v401 import inputs
from .. import media
from pathlib import Path
from tempfile import TemporaryDirectory
import copy

SPEC = spec(
    "增量全量复演",
    "为两分钟内成片新建临时缓存，只改选中的一镜字幕。执行基准、增量、全量三轮制作并全帧比较。",
    field("index", "修改镜号", 1, "number", min=1, max=24, step=1),
    field("label", "新字幕", "请对照原始记录。"),
)


def fingerprints(folder):
    path = folder / "movie.mp4"
    pixels = media._run(
        media.FF + ["-i", str(path), "-map", "0:v:0", "-f", "framemd5", "-"],
        timeout=300,
    )
    checks = [
        x.split(b",")[-1].decode().strip()
        for x in pixels.splitlines()
        if x and not x.startswith(b"#")
    ]
    return dict(
        video=checks,
        audio=media._hash(folder / "narration.wav")
        if (folder / "narration.wav").exists()
        else None,
        subtitle=media._hash(folder / "captions.srt"),
    )


def diff(a, b):
    mismatch = [i for i, (l, r) in enumerate(zip(a["video"], b["video"])) if l != r]
    if len(a["video"]) != len(b["video"]):
        mismatch.append(min(len(a["video"]), len(b["video"])))
    return dict(
        first_mismatch=mismatch[0] if mismatch else None,
        audio_equal=a["audio"] == b["audio"],
        subtitle_equal=a["subtitle"] == b["subtitle"],
        frames=len(a["video"]),
        equal=a == b,
    )


def run(ctx, d):
    r = report(ctx)
    require(r["frames"] <= 24 * 120, "本地三轮复演限两分钟以内")
    p = inputs(ctx)
    index = number(d["index"], 1, len(p["shots"])) - 1
    q = copy.deepcopy(p)
    item = q["shots"][index]
    label = clean(d["label"], 100)
    require(
        label != (item["caption"] or item["narration"]), "请提供与原字幕不同的测试文案"
    )
    item["caption"] = label
    with TemporaryDirectory() as folder:
        root = Path(folder)
        initial = media.render(p, root / "pre", root / "warm")
        inc = media.render(q, root / "a", root / "warm")
        full = media.render(q, root / "b", root / "cold")
        result = diff(fingerprints(root / "a"), fingerprints(root / "b"))
    require(
        initial["audio"] == inc["audio"] == full["audio"] == r["audio"],
        "三轮声音模式与原片不符",
    )
    require(
        item["id"] not in inc["reused"] and result["frames"] == inc["frames"],
        "缓存未失效或帧数不全",
    )
    result.update(
        reused=inc["reused"],
        rebuilt=inc["rendered"],
        full=full["sha256"],
        incremental=inc["sha256"],
    )
    dump(ctx, "cache-proof.json", result)
    return dict(
        summary=f"{result['frames']} 帧 · 复用 {len(inc['reused'])} 镜 · "
        + ("一致" if result["equal"] else "存在差异"),
        data=result,
        rows=[
            {
                "镜号": s["id"],
                "画面复用": str(s["picture_cached"]),
                "录音复用": str(s["audio_cached"]),
            }
            for s in inc["shots"]
        ],
        warnings=[] if result["equal"] else ["增量结果存在差异，禁止复用本次测试结果"],
    )
