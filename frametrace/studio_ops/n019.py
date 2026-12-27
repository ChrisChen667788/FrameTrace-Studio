from ..production import *

"""Build review-only proxies and frame-bound annotations."""
import subprocess, tempfile
from .v101 import examine
from .n017 import sha

SPEC = spec(
    "裸片代理与帧注",
    "从视频片段制作本地审片代理和原片时间码批注，保留原始帧时间。",
    upload("video", "本地 MP4", ".mp4"),
    num("start", "起点秒", 0, 0, 86400),
    num("length", "片段秒", 4, 0.1, 45),
    grid("notes", "相对片段的批注", [{"sec": 0, "text": "核对开场姿态"}]),
)


def run(ctx, d):
    b = d["video"]
    meta = examine(b, d["video_name"])
    need(d["video_name"].lower().endswith(".mp4"), "请选择视频")
    start = d["start"]
    length = min(meta["features"]["秒"] - start, d["length"])
    need(length >= 0.08, "选段超出视频范围")
    rows = []
    for n in seq(d["notes"], 100):
        t = real(n["sec"], 0, length)
        need(t < length, "批注超出片段")
        rows.append(
            {"原片秒": round(start + t, 6), "代理秒": t, "批注": expect(n["text"], 500)}
        )
    out = ctx.out / "proxy.mp4"
    with tempfile.NamedTemporaryFile(suffix=".mp4") as f:
        f.write(b)
        f.flush()
        p = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-y",
                "-threads",
                "2",
                "-ss",
                str(start),
                "-protocol_whitelist",
                "file",
                "-i",
                f.name,
                "-t",
                str(length),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-map_metadata",
                "-1",
                "-vf",
                "scale=640:360:force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v",
                "libx264",
                "-threads",
                "2",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-movflags",
                "+faststart",
                str(out),
            ],
            capture_output=True,
            timeout=90,
        )
        need(
            not p.returncode and out.is_file() and out.stat().st_size > 100,
            "代理制作失败",
        )
    facts = examine(out.read_bytes(), out.name)["features"]
    doc = dict(source=sha(b), start=start, duration=length, proxy=facts, notes=rows)
    dump(ctx, "annotation.json", doc)
    return result(
        f"审片代理 {facts['秒']:.2f} 秒 · {len(rows)} 条批注",
        rows,
        ["不推断原有分镜和可编辑图层。"],
        **doc,
    )
