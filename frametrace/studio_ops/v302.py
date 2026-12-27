"""Only local verified Blender jobs. Publish the video after decoding every frame."""

import json
import subprocess
import tempfile
from pathlib import Path

from .v300 import choice, digest, dump, get, number, spec, val
from .v301 import base, invoke, look

SPEC = spec(
    "动态棚拍输出",
    "本版模型和环绕轨道生成 24 fps 无声 H.264。建议先设 24 帧试拍，再增加时长和采样。CPU 作业可能持续数分钟。",
    *look,
    choice("format", "画幅", "960 × 540", "1280 × 720", "1920 × 1080"),
    number("samples", "Cycles 采样", 6, 2, 32, True),
)


def checked(args):
    try:
        return subprocess.run(
            args,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=200,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(
            "本机媒体工具不可用或解码失败，请检查 FFmpeg 和 ffprobe"
        ) from e


def verify(path, count, width):
    raw = checked(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=width,height,avg_frame_rate,nb_read_frames",
            "-of",
            "json",
            str(path),
        ]
    )
    info = json.loads(raw)["streams"]
    if (
        not info
        or info[0].get("nb_read_frames") != str(count)
        or info[0]["width"] != width
        or info[0]["height"] != width * 9 // 16
        or info[0]["avg_frame_rate"] != "24/1"
    ):
        raise ValueError("回读的画幅、帧数或帧率不符")
    return info[0]


def video(folder, path, count, width):
    if not all((folder / f"view_{i:04d}.png").is_file() for i in range(1, count + 1)):
        raise ValueError("棚拍序列缺帧")
    checked(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            "24",
            "-start_number",
            "1",
            "-i",
            str(folder / "view_%04d.png"),
            "-frames:v",
            str(count),
            "-an",
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(path),
        ]
    )
    return verify(path, count, width)


def run(ctx, d):
    if d["format"] not in SPEC["fields"][-2]["options"]:
        raise ValueError("不支持的画幅")
    width = int(d["format"].split()[0])
    samples = val(d["samples"], 2, 32, True)
    recipe = base(ctx, d, get(ctx)["track"])
    count = len(recipe["track"])
    with tempfile.TemporaryDirectory(dir=ctx.out) as tmp:
        folder = Path(tmp)
        invoke(ctx, recipe, folder, width, samples, render=True)
        meta = video(folder, ctx.out / "shot.mp4", count, width)
    payload = dict(
        **recipe,
        samples=samples,
        video=meta,
        sha256=digest((ctx.out / "shot.mp4").read_bytes()),
    )
    dump(ctx.out, "render.json", payload)
    return dict(summary=f"已回读 {count} 帧 · {width} 像素宽 · 24 fps", data=payload)
