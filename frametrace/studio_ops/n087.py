"""Lossless RGB environment-only candidate with verified decoded locked pixels."""

import subprocess, json, io, hashlib, tempfile
from pathlib import Path
from fractions import Fraction
from PIL import Image, ImageChops
from ..production import spec, text, need, upload, result, dump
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
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=50,
            **kw,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError("媒体解码或无损编码失败") from e


def decode(p, tmp):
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
    rate = Fraction(v["avg_frame_rate"])
    need(
        3 <= n <= 160
        and w * h <= 2073600
        and w * h * n <= 60000000
        and rate == Fraction(v["r_frame_rate"])
        and 1 <= rate <= 60
        and abs(float(v["duration"]) - float(n / rate)) < 0.001
        and abs(float(v.get("start_time", 0))) < 0.001,
        "须为零起点恒帧率，3–160 帧，总像素不超过 6000 万",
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
    )["packets"]
    need(
        len(times) == n
        and all(
            abs(t - float(i / rate)) <= 0.0001
            for i, t in enumerate(sorted(float(z["pts_time"]) for z in times))
        ),
        "帧时间戳不连续",
    )
    proc(
        [
            "ffmpeg",
            "-nostdin",
            *opts,
            "-noautorotate",
            "-xerror",
            "-i",
            str(p),
            "-an",
            "-frames:v",
            str(n + 1),
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            str(tmp),
        ]
    )
    need(tmp.stat().st_size == w * h * n * 3, "解码长度异常")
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
        A = root / "a"
        B = root / "b"
        C = root / "c"
        w, h, n, fps = info = decode(src, A)
        need(decode(cand, B) == info, "分辨率、帧数、帧率必须相同")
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
        changed = 0
        size = w * h * 3
        with A.open("rb") as a, B.open("rb") as b, C.open("wb") as c:
            for i in range(n):
                x = a.read(size)
                y = b.read(size)
                z = (
                    x
                    if i in (0, n - 1)
                    else Image.composite(
                        Image.frombytes("RGB", (w, h), x),
                        Image.frombytes("RGB", (w, h), y),
                        tracked(mask, i),
                    ).tobytes()
                )
                if z != x:
                    changed += 1
                c.write(z)
        need(changed, "候选未改变环境")
        out = ctx.out / "overlay.mp4"
        proc(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pixel_format",
                "rgb24",
                "-video_size",
                f"{w}x{h}",
                "-framerate",
                str(fps),
                "-i",
                str(C),
                "-c:v",
                "libx264rgb",
                "-qp",
                "0",
                "-preset",
                "veryfast",
                "-an",
                "-y",
                str(out),
            ]
        )
        need(
            out.stat().st_size < 40000000 and decode(out, root / "verify") == info,
            "输出超限或时间轴变化",
        )
        with (root / "verify").open("rb") as r, C.open("rb") as c, A.open("rb") as a:
            blank = Image.new("RGB", (w, h))
            for i in range(n):
                x = a.read(size)
                z = r.read(size)
                need(z == c.read(size), "回读像素不同")
                delta = ImageChops.difference(
                    Image.frombytes("RGB", (w, h), x), Image.frombytes("RGB", (w, h), z)
                )
                need(
                    not Image.composite(delta, blank, tracked(mask, i)).getbbox(),
                    "锁区像素变化",
                )
    data = dict(
        review=ticket,
        channel=channel,
        frames=n,
        fps=str(fps),
        changed=changed,
        tracks=d.get("tracks", []),
        locked=hist[255],
        sha={
            k: hashlib.sha256(d[k]).hexdigest() for k in ("source", "candidate", "mask")
        },
    )
    dump(ctx, "locked.json", data)
    return result(
        f"{changed} 帧环境变化 · 锁区逐帧一致",
        [dict(帧数=n, 保护像素=hist[255], 帧率=str(fps))],
        ["静态蒙版不跟踪移动物体。需复核遮挡、语义及重新配音。"],
        **data,
    )
