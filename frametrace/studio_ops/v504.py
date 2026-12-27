"""Digest check, bounded stream probe and complete local decode of a provider return."""

import subprocess, json, hashlib
from ..production import spec, upload, text, num, toggle, need, result, dump, real
from .v500 import code, positive

SPEC = spec(
    "回片核验入库",
    "按独立取得的 SHA-256 核对已下载的可信 MP4，实读视频和音轨并完整解码。仅支持单视频、至多一条音轨、120 秒内成片。",
    text("order", "订单号", "ORDER-01"),
    upload("movie", "可信 MP4 文件", ".mp4"),
    text("sha", "供应方 SHA-256"),
    num("minimum", "最低宽度 px", 1280, 16, 4096, step=1),
    num("seconds", "预期秒数", 10, 0.1, 120),
    num("tolerance", "允许时差秒", 0.1, 0, 5),
    toggle("audio", "必须有音轨", True),
)


def run(ctx, d):
    order = code(d["order"])
    data = d["movie"]
    need(
        data and len(data) <= 40 * 1024**2 and data[4:8] == b"ftyp",
        "请提供 40 MiB 内的有效 MP4",
    )
    sha = hashlib.sha256(data).hexdigest()
    need(sha == d["sha"].strip().lower(), "回片摘要不符")
    minw = positive(d["minimum"], 4096, 16)
    secs = real(d["seconds"], 0.1, 120)
    tol = real(d["tolerance"], 0, 5)
    path = ctx.out / "delivery.mp4"
    path.write_bytes(data)
    opts = ["-v", "error", "-protocol_whitelist", "file", "-f", "mov"]
    try:
        probe = subprocess.run(
            [
                "ffprobe",
                *opts,
                "-show_entries",
                "stream=codec_type,codec_name,width,height,duration,channels:format=duration",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            check=True,
            timeout=12,
        )
        obj = json.loads(probe.stdout)
        tracks = obj["streams"]
        video = [x for x in tracks if x["codec_type"] == "video"]
        audio = [x for x in tracks if x["codec_type"] == "audio"]
        need(
            len(video) == 1 and len(audio) <= 1 and len(tracks) == 1 + len(audio),
            "仅接收单视频及可选单音轨",
        )
        video = video[0]
        duration = real(float(video["duration"]), 0.01, 120)
        need(
            minw <= video["width"] <= 4096
            and 16 <= video["height"] <= 4096
            and abs(duration - secs) <= tol + 1e-6,
            "分辨率或视频时长未达要求",
        )
        need(
            abs(float(obj["format"]["duration"]) - duration) <= 0.25,
            "封装与画面时长不一致",
        )
        need(not d["audio"] or audio, "缺少要求的音轨")
        if audio:
            need(
                audio[0].get("channels", 0) > 0
                and abs(float(audio[0]["duration"]) - duration) <= 0.25,
                "音轨与视频时长不符",
            )
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                *opts,
                "-xerror",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
                "-f",
                "null",
                "-",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=60,
            check=True,
        )
    except (OSError, KeyError, subprocess.SubprocessError) as e:
        raise ValueError("读取或完整解码失败，请检查 FFmpeg、时长与文件完整性") from e
    report = dict(
        order=order,
        sha256=sha,
        seconds=duration,
        audio=bool(audio),
        width=video["width"],
        height=video["height"],
        customer_approved=False,
    )
    dump(ctx, "return.json", report)
    return result(
        "回片摘要、时长和解码通过",
        [
            {
                "请求号": order,
                "编码": video["codec_name"],
                "宽": video["width"],
                "高": video["height"],
                "时长": duration,
                "音频": audio[0]["codec_name"] if audio else "无",
            }
        ],
        ["音轨存在不能证明可听性，仍需人工复核内容、许可和响度。"],
        **report,
    )
