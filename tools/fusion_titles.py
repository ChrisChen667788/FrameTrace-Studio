"""Render the six-shot wet grinding film's transparent UHD graphics track.

Usage: python tools/fusion_titles.py audio/narration.srt work/titles
Pillow paints only change frames. FFmpeg holds each until the next 24 Hz
edit point. Feed titles.mov as the second input to overlay=alpha=straight.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H, RATE = 3840, 2160, 24
SHOT = 10 * RATE
CHAPTERS = (
    ("WET GRINDING", "球磨机里的湿磨", "工业剖视  ·  工作原理"),
    ("DRIVE TRAIN", "从齿轮到筒体", "传动端  ·  齿轮啮合"),
    ("MILL CHARGE", "筒体内部", "局部算例  ·  慢放与回看"),
    ("BOND FAILURE", "矿团解体", "慢放回看  ·  算例终值"),
    ("FLUID DRAG", "固液动量交换", "近似液面  ·  叠加满筒流场"),
    ("FIELD CALIBRATION", "从模拟到实机", "数值示范  ·  未经实机标定"),
)
COUNT = SHOT * len(CHAPTERS)
WHITE = "#f4f7f9"
GOLD = "#ffd286"
ICE = "#d0e1ea"
INK = (4, 16, 28)
MONO = "/System/Library/Fonts/Menlo.ttc"


def timecode(value: str) -> int:
    h, m, s, ms = map(int, re.split("[:,]", value))
    # Sample the SRT at the start of each frame, with half-open intervals.
    return (((h * 3600 + m * 60 + s) * 1000 + ms) * RATE + 999) // 1000


def subtitles(path: Path) -> list[tuple[int, int, str]]:
    cues = []
    for block in re.split(r"\n\s*\n", path.read_text(encoding="utf-8-sig").strip()):
        idx, stamp, msg = block.split("\n", 2)
        start, end = map(timecode, stamp.split(" --> "))
        if int(idx) != len(cues) + 1 or not (0 <= start < end <= COUNT):
            raise ValueError(f"Invalid cue {idx}")
        if cues and start < cues[-1][1]:
            raise ValueError(f"Overlapping cue {idx}")
        cues.append((start, end, msg))
    if len(cues) != 12:
        raise ValueError("Expected the 12 approved wet grinding cues")
    return cues


@lru_cache
def pingfang():
    """Resolve either a system font or an on-demand macOS font asset."""
    if explicit := os.environ.get("FT_PINGFANG_TTC"):
        return explicit
    classic = Path("/System/Library/Fonts/PingFang.ttc")
    if classic.is_file():
        return classic
    assets = Path("/System/Library/AssetsV2")
    return next(assets.glob("*Font*/*.asset/AssetData/PingFang.ttc"), "PingFang.ttc")


@lru_cache
def font(size, weight="Medium"):
    if weight == "Mono":
        return ImageFont.truetype(MONO, size)
    path = pingfang()
    for i in range(12):
        face = ImageFont.truetype(path, size, index=i)
        if face.getname() == ("PingFang SC", weight):
            return face
    raise ValueError("Set FT_PINGFANG_TTC to PingFang.ttc with SC weights")


def gradient(size, direction):
    """Falloff calculated at low resolution, enlarged using bicubic filtering."""
    a = Image.new("L", (384, 96))
    values = []
    for y in range(96):
        v = y / 95
        for x in range(384):
            u = x / 383
            if direction == "lower":
                opacity = 210 * v * v * (3 - 2 * v)
            else:
                left = max(0, min(1, (0.45 - u) * 4))
                right = max(0, min(1, (u - 0.72) * 6))
                opacity = 226 * (left + 0.80 * right) * (1 - v**2) ** 2
            values.append(round(opacity))
    a.putdata(values)
    layer = Image.new("RGBA", size, INK)
    layer.putalpha(a.resize(size, Image.Resampling.BICUBIC))
    return layer


def heading(index, progress, physics=None):
    layer = Image.new("RGBA", (1440, 650))
    draw = ImageDraw.Draw(layer)
    label, heading, description = CHAPTERS[index]
    if physics and index == 4:
        description = "三维粒子法  ·  自由液面示意"
    x = 182 + round(42 * (1 - progress))
    draw.rectangle((x, 152, x + round(98 * progress), 159), fill=GOLD)
    draw.text(
        (x + 128, 155),
        f"{index + 1:02} / 06   {label}",
        font=font(34, "Mono"),
        fill=GOLD,
        anchor="lm",
    )
    opening = index == 0
    draw.text(
        (x - 4, 222),
        heading,
        font=font(116 if opening else 86, "Semibold"),
        fill=WHITE,
        anchor="lt",
    )
    draw.text(
        (x, 379 if opening else 344), description, font=font(46), fill=ICE, anchor="lt"
    )
    if index == 3:
        draw.text(
            (x, 429),
            f"72 条连接中断开 {physics[0] if physics else 39} 条",
            font=font(48, "Semibold"),
            fill=GOLD,
            anchor="lt",
        )
        draw.text(
            (x, 503),
            f"12 个矿团 → {physics[1] if physics else 21} 个连通组（含单粒）",
            font=font(46),
            fill=WHITE,
            anchor="lt",
        )
    if index == 4:
        draw.text(
            (x, 425),
            "箭头表示局部流向，长度已放大"
            if physics
            else "箭头取自满筒算例，长度已放大",
            font=font(42),
            fill=ICE,
            anchor="lt",
        )
    layer.putalpha(layer.getchannel("A").point(lambda a: round(a * progress)))
    return layer


def prepare():
    layer = Image.new("RGBA", (W, H))
    layer.paste(gradient((W, 990), "upper"))
    layer.paste(gradient((W, 490), "lower"), (0, H - 490))
    brand = Image.new("RGBA", (450, 100))
    draw = ImageDraw.Draw(brand)
    draw.text((448, 52), "FRAMETRACE", font=font(35, "Mono"), fill=WHITE, anchor="rm")
    draw.line((197, 29, 197, 74), fill=GOLD, width=4)
    draw.text((164, 49), "镜证", font=font(49, "Semibold"), fill=WHITE, anchor="rm")
    layer.alpha_composite(brand, (W - 632, 103))
    return layer


def caption(frame, text):
    layer = Image.new("RGBA", (W, 240))
    draw = ImageDraw.Draw(layer)
    kw = {"font": font(72), "anchor": "mm", "align": "center", "stroke_width": 4}
    left, top, right, bottom = draw.multiline_textbbox((W // 2, 120), text, **kw)
    if left < W * 0.07 or right > W * 0.93 or top < 0 or bottom > 239:
        raise ValueError(f"Caption overflows safe area: {text}")
    draw.multiline_text(
        (W // 2, 120), text, fill=WHITE, stroke_fill=(1, 8, 14, 170), **kw
    )
    frame.alpha_composite(layer, (0, H - 330))


def produce(srt: Path, dest: Path, physics=None):
    dest.mkdir(exist_ok=True, parents=True)
    cues = subtitles(srt)
    base = prepare()
    events = {0, COUNT - 1}
    for start, end, _ in cues:
        events.update([start, min(COUNT - 1, end)])
    for start in range(0, COUNT, SHOT):
        events.update(range(start, start + 13, 2))
        events.update(range(start + SHOT - 8, start + SHOT, 2))
    events = sorted(events)
    lines = ["ffconcat version 1.0"]
    for n, stop in zip(events, [*events[1:], COUNT], strict=True):
        index, local = divmod(n, SHOT)
        a = min(1, local / 12, (SHOT - local) / 8)
        reveal = 1 - (1 - a) ** 3 if local < 12 else a
        frame = base.copy()
        frame.alpha_composite(heading(index, reveal, physics))
        for start, end, message in cues:
            if start <= n < end:
                caption(frame, message)
        name = f"layer-{n:04d}.png"
        frame.save(dest / name, compress_level=1)
        lines.extend(
            [
                f"file '{name}'",
                "option framerate 24",
                f"duration {(stop - n) / RATE:.9f}",
            ]
        )
    manifest = dest / "titles.ffconcat"
    manifest.write_text("\n".join(lines) + "\n")
    mov = dest / "titles.mov"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-safe",
            "0",
            "-f",
            "concat",
            "-i",
            str(manifest),
            "-c:v",
            "copy",
            "-video_track_timescale",
            "24000",
            str(mov),
        ],
        check=True,
    )
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=width,height,pix_fmt,duration,time_base:packet=pts,duration",
                "-of",
                "json",
                str(mov),
            ]
        )
    )
    stream = probe["streams"][0]
    packets = probe["packets"]
    if (stream["width"], stream["height"], stream["pix_fmt"], stream["time_base"]) != (
        W,
        H,
        "rgba",
        "1/24000",
    ) or not math.isclose(float(stream["duration"]), 60):
        raise ValueError(stream)
    if [p["pts"] for p in packets] != [n * 1000 for n in events] or [
        p["pts"] + p["duration"] for p in packets
    ] != [n * 1000 for n in [*events[1:], COUNT]]:
        raise ValueError("Unaligned change frames")
    result = {
        "stream": stream,
        "keyframes": len(packets),
        "physics": physics,
        "frames": COUNT,
        "cues": cues,
        "bytes": mov.stat().st_size,
    }
    (dest / "timing.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    )
    print(mov, stream, result["keyframes"], result["bytes"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("srt", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    produce(args.srt, args.destination)
