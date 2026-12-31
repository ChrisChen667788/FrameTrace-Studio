"""Lossless RGB environment-only candidate with verified decoded locked pixels."""

import hashlib
import io
import json
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

from PIL import Image

from ..asset_review.stream import combine
from ..production import dump, need, result, spec, text, upload
from .v500 import code

SPEC = spec(
    "锁区合成与逐帧回读",
    "等长等速 MP4 静止机位切片，白色区域保留原片，首尾帧整幅锁定。输出无声无损 RGB 候选与原片备份。",
    upload("source", "可信原片", ".mp4"),
    upload("candidate", "环境候选", ".mp4"),
    upload("mask", "同尺寸黑白 PNG，白色锁定", ".png"),
    text("review", "锁区及事实审核号"),
    text("channel", "候选来源与版本代号", "Seedance"),
)


def proc(args, **kw):
    try:
        return subprocess.run(
            args,
            check=True,
            capture_output=True,
            timeout=50,
            **kw,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("媒体解码或无损编码失败") from e


def probe(p):
    opts = ["-v", "error", "-protocol_whitelist", "file", "-f", "mov"]
    obj = json.loads(
        proc(
            [
                "ffprobe",
                *opts,
                "-show_entries",
                "stream=width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,start_time",
                "-select_streams",
                "v",
                "-of",
                "json",
                str(p),
            ]
        )
    )["streams"]
    need(len(obj) == 1, "仅接受单视频流")
    v = obj[0]
    w, h = v["width"], v["height"]
    n = int(v.get("nb_frames", "0"))
    try:
        rate = Fraction(v["avg_frame_rate"])
        reported_rate = Fraction(v["r_frame_rate"])
    except (KeyError, ZeroDivisionError, ValueError) as exc:
        raise ValueError("无法确定恒定帧率") from exc
    need(
        3 <= n <= 3600
        and 0 < min(w, h) <= 2160
        and max(w, h) <= 3840
        and w * h * n <= 3_100_000_000
        and rate > 0
        and n / rate <= 60
        and rate == reported_rate
        and 1 <= rate <= 60
        and abs(float(v.get("duration", "nan")) - float(n / rate)) < 0.001
        and abs(float(v.get("start_time", 0))) < 0.001,
        "须为零起点恒帧率，至少 3 帧，最长 60 秒，最高 UHD，总像素不超过 31 亿",
    )
    times = json.loads(
        proc(
            [
                "ffprobe",
                *opts,
                "-select_streams",
                "v",
                "-show_entries",
                "packet=pts_time",
                "-of",
                "json",
                str(p),
            ]
        )
    ).get("packets", [])
    need(
        len(times) == n
        and all(
            abs(t - float(i / rate)) <= 0.0001
            for i, t in enumerate(
                sorted(float(z.get("pts_time", "nan")) for z in times)
            )
        ),
        "帧时间戳不连续",
    )
    return (w, h, n, rate)


def run(ctx, d):
    ticket = code(d["review"])
    channel = code(d["channel"])
    need(
        all(
            d.get(k) and len(d[k]) < 40000000 and d[k][4:8] == b"ftyp"
            for k in ("source", "candidate")
        ),
        "需要 MP4 输入",
    )
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        src = ctx.out / "original.mp4"
        src.write_bytes(d["source"])
        cand = root / "source.mp4"
        cand.write_bytes(d["candidate"])
        w, h, n, fps = info = probe(src)
        need(probe(cand) == info, "分辨率、帧数、帧率必须相同")
        with Image.open(io.BytesIO(d["mask"]), formats=["PNG"]) as im:
            need(
                im.size == (w, h) and im.mode in ("L", "1") and not im.is_animated,
                "需同尺寸灰度 PNG",
            )
            mask = im.convert("L")
        hist = mask.histogram()
        need(hist[0] and hist[255] and hist[0] + hist[255] == w * h, "需纯黑白两色")
        from ..enterprise8.compose import lock_tracks

        tracked = lock_tracks(d.get("tracks", []), w, h, n)
        target = root / "composite.mp4"
        changed, digest = combine(src, cand, target, mask, tracked, info, probe)
        (ctx.out / "overlay.mp4").write_bytes(target.read_bytes())
    data = {
        "review": ticket,
        "channel": channel,
        "frames": n,
        "fps": str(fps),
        "changed": changed,
        "decoded_sha256": digest,
        "verified_frames": n,
        "locked_pixel_changes": 0,
        "handoff_frames": [0, n - 1],
        "occlusion_reviewed": False,
        "tracks": d.get("tracks", []),
        "locked": hist[255],
        "sha": {
            k: hashlib.sha256(d[k]).hexdigest() for k in ("source", "candidate", "mask")
        },
    }
    dump(ctx, "locked.json", data)
    return result(
        f"{changed} 帧环境变化 · 锁区逐帧一致",
        [{"帧数": n, "保护像素": hist[255], "帧率": str(fps)}],
        ["静态蒙版不跟踪移动物体。需复核遮挡、语义及重新配音。"],
        **data,
    )
