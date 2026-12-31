"""Offline PNG → silent H.264 checks, brightness and flash leads.

Cuts are 1-based first frames of shots. Technical mismatches raise ValueError.
Warnings are review hints only: block means are not motion compensated. They
can flag moving highlights and miss small defects, slow flicker or similar
wrong frames. A matching thumbnail is not proof of visual or editorial quality.
"""

import hashlib
import json
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

_MOV = (
    "-v",
    "error",
    "-protocol_whitelist",
    "file",
    "-f",
    "mov",
    "-enable_drefs",
    "0",
    "-use_absolute_path",
    "0",
)
_LIMITS = {
    "mae": 6.0,
    "dark_luma": 9,
    "dark_fraction": 0.45,
    "bright_luma": 246,
    "bright_fraction": 0.03,
    "mean_step": 16,
    "tile_pulse": 18,
    "neighbor_tolerance": 8,
}


def _run(cmd, output=subprocess.PIPE):
    result = subprocess.run(
        cmd, stdout=output, stderr=subprocess.PIPE, timeout=600, check=False
    )
    if result.returncode or result.stderr:
        raise ValueError(f"{cmd[0]} 无法完整读取成片")
    return result.stdout


def _probe(movie, count, fps):
    entries = (
        "stream=codec_type,codec_name,width,height,pix_fmt,avg_frame_rate,time_base,"
        "duration_ts,sample_aspect_ratio,color_space,color_transfer,color_range:"
        "stream_side_data=rotation:frame=pts,width,height,pix_fmt"
    )
    data = json.loads(
        _run(
            [
                "ffprobe",
                *_MOV,
                "-show_entries",
                entries,
                "-of",
                "json",
                movie,
            ]
        )
    )
    if len(data.get("streams", [])) != 1:
        raise ValueError("只接受单路无声视频")
    v = data["streams"][0]
    if (
        v.get("codec_type") != "video"
        or v.get("codec_name") != "h264"
        or v.get("pix_fmt") != "yuv420p"
        or v.get("sample_aspect_ratio", "1:1") != "1:1"
        or v.get("color_transfer") in ("smpte2084", "arib-std-b67")
        or any(s.get("rotation") for s in v.get("side_data_list", []))
    ):
        raise ValueError("要求无旋转、方形像素的 SDR H.264 yuv420p 画面")
    rows = data.get("frames", [])
    if len(rows) != count:
        raise ValueError(f"成片 {len(rows)} 帧，源画面 {count} 帧")
    unit = Fraction(v["time_base"])
    if (
        unit <= 0
        or Fraction(v["avg_frame_rate"]) != fps
        or v.get("duration_ts", 0) * unit * fps != count
    ):
        raise ValueError("成片帧率或总时长错误")
    for i, row in enumerate(rows):
        if row.get("pts", -1) * unit * fps != i:
            raise ValueError(f"第 {i + 1} 帧时间戳错误")
        if any(row.get(k) != v[k] for k in ("width", "height", "pix_fmt")):
            raise ValueError(f"第 {i + 1} 帧规格发生变化")
    return v, [row["pts"] for row in rows]


def _warnings(samples, cuts):
    out = []
    for i, frame in enumerate(samples, start=1):
        for metric in ("dark_fraction", "bright_fraction"):
            if frame[metric] > _LIMITS[metric]:
                out.append({"frame": i, "type": metric, "value": frame[metric]})
        if i < 2 or i in cuts:
            continue
        delta = abs(frame["luma"] - samples[i - 2]["luma"])
        if delta > _LIMITS["mean_step"]:
            out.append({"frame": i, "type": "mean_step", "value": round(delta, 3)})
        if i < 3 or i - 1 in cuts:
            continue
        # Detect a one-frame excursion which returns to its local baseline.
        before, center, after = (s["tiles"] for s in samples[i - 3 : i])
        scores = [
            min(abs(b - a), abs(b - c))
            if abs(a - c) <= _LIMITS["neighbor_tolerance"]
            else 0
            for a, b, c in zip(before, center, after)
        ]
        peak = max(scores)
        if peak > _LIMITS["tile_pulse"]:
            cell = scores.index(peak)
            out.append(
                {
                    "frame": i - 1,
                    "type": "tile_pulse",
                    "value": peak,
                    "column": 1 + cell % 8,
                    "row": 1 + cell // 8,
                }
            )
    return out


def check(paths, movie, fps=24, *, cuts=()):
    """Check every PTS and RGB thumbnail. Paths must follow exact edit order."""
    paths = list(paths)
    if not paths or type(fps) is not int or not 1 <= fps <= 240:
        raise ValueError("需要非空帧清单和有效整数帧率")
    cuts = list(cuts)
    if any(type(c) is not int or not 1 <= c <= len(paths) for c in cuts):
        raise ValueError("切点需为新镜头第一个帧号，从 1 起算")
    movie = Path(movie).resolve(strict=True)
    stream, pts = _probe(movie, len(paths), fps)
    w, h = stream["width"], stream["height"]
    size = (160, max(1, round(h * 160 / w)))
    length = 3 * size[0] * size[1]
    samples = []
    with tempfile.TemporaryFile() as raw:
        _run(
            [
                "ffmpeg",
                "-nostdin",
                "-xerror",
                *_MOV,
                "-i",
                movie,
                "-an",
                "-vf",
                f"scale={size[0]}:{size[1]}:flags=area,format=rgb24",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "-",
            ],
            raw,
        )
        if raw.tell() != len(paths) * length:
            raise ValueError("解码帧数量与源画面不符")
        raw.seek(0)
        for i, path in enumerate(paths, start=1):
            with Path(path).open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
                source.seek(0)
                with Image.open(source, formats=["PNG"]) as im:
                    if im.size != (w, h) or im.n_frames != 1:
                        raise ValueError(f"第 {i} 帧源图规格错误")
                    ref = im.convert("RGB").resize(size, Image.Resampling.BOX)
            actual = Image.frombytes("RGB", size, raw.read(length))
            mae = sum(ImageStat.Stat(ImageChops.difference(ref, actual)).mean) / 3
            if mae > _LIMITS["mae"]:
                raise ValueError(f"第 {i} 帧与源图不符，RGB MAE {mae:.4f}")
            gray = actual.convert("L")
            hist = gray.histogram()
            samples.append(
                {
                    "frame": i,
                    "pts": pts[i - 1],
                    "source_sha256": digest,
                    "mae": round(mae, 5),
                    "luma": round(ImageStat.Stat(gray).mean[0], 3),
                    "dark_fraction": round(
                        sum(hist[: _LIMITS["dark_luma"] + 1]) / sum(hist), 5
                    ),
                    "bright_fraction": round(
                        sum(hist[_LIMITS["bright_luma"] :]) / sum(hist), 5
                    ),
                    "tiles": list(
                        gray.resize((8, 5), Image.Resampling.BOX).get_flattened_data()
                    ),
                }
            )
    with movie.open("rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    errors = [s["mae"] for s in samples]
    return {
        "width": w,
        "height": h,
        "fps": fps,
        "frames": len(paths),
        "sha256": digest,
        "stream": stream,
        "thumbnail": list(size),
        "max_mae": max(errors),
        "mean_mae": round(sum(errors) / len(errors), 5),
        "cuts": sorted(set(cuts)),
        "limits": dict(_LIMITS),
        "tile_grid": [8, 5],
        "warnings": _warnings(samples, set(cuts)),
        "samples": samples,
    }
