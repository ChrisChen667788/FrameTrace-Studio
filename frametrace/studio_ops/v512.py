"""Local consent-bound recording, with a short duration and audio-only output."""

from ..production import spec, upload, toggle, result, need
import array, subprocess, sys, wave, math
from ..package import digest

SPEC = spec(
    "按键录音台",
    "主动授权后录制，停止并试听，选入后才可归档。也可选择已有音频。失焦自动停止，限 120 秒。",
    upload("audio", "待归档录音", ".wav,.webm,.mp4,.m4a,.ogg"),
    toggle("consent", "已获内部录音与使用许可"),
)


def decode(blob, folder):
    need(
        isinstance(blob, bytes) and 12 < len(blob) <= 16 * 1024**2,
        "录音须为 16 MiB 以内的音频",
    )
    if blob[:4] == b"RIFF" and blob[8:12] == b"WAVE":
        fmt = "wav"
    elif blob.startswith(b"\x1aE\xdf\xa3"):
        fmt = "matroska"
    elif blob[4:8] == b"ftyp":
        fmt = "mov"
    elif blob[:4] == b"OggS":
        fmt = "ogg"
    else:
        raise ValueError("录音格式无效")
    f = folder / "review-in"
    try:
        f.write_bytes(blob)
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            fmt,
            "-i",
            str(f),
            "-t",
            "120.5",
            "-vn",
            "-map",
            "0:a:0",
            "-ac",
            "1",
            "-ar",
            "48000",
            "-f",
            "s16le",
            "pipe:1",
        ]
        x = subprocess.run(cmd, capture_output=True, timeout=35)
        need(x.returncode == 0, "请检查录音是否含有效音轨")
        data = x.stdout
    finally:
        f.unlink(missing_ok=True)
    need(4800 <= len(data) <= 120 * 96000, "录音时长须为 0.05 至 120 秒")
    pcm = array.array("h", data)
    if sys.byteorder == "big":
        pcm.byteswap()
    peak = max(abs(min(pcm)), max(pcm))
    need(peak >= 33 and max(pcm) != min(pcm), "音轨静音、直流或过弱，请重录")
    return data, round(20 * math.log10(peak / 32768), 2)


def run(ctx, d):
    need(d["consent"] is True, "请核对录音与内部使用许可")
    pcm, peak = decode(d["audio"], ctx.out)
    path = ctx.out / "recording.wav"
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, 48000, len(pcm) // 2, "NONE", "NONE"))
        w.writeframes(pcm)
    seconds = round(len(pcm) / 96000, 4)
    return result(
        f"录音 {seconds} 秒 · 采样峰值 {peak} dBFS",
        rows=[
            {
                "样点": len(pcm) // 2,
                "采样率 Hz": 48000,
                "声道": "单声道",
                "最大样点 dBFS": peak,
            }
        ],
        warnings=["接近满量程，建议检查削波。"] if peak >= -0.1 else [],
        seconds=seconds,
        peak=peak,
        sha256=digest(path),
        scope="内部",
    )
