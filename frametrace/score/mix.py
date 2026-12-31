"""Offline preview of an authorized #60 local score and an unchanged dialogue source.

The caller rebuilds the storyboard from a verified grant and rejects its issues.
A plan digest alone neither grants rights nor certifies speech intelligibility.
"""

import json
import math
import re
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import BinaryIO

from ..advisor.datafilm import check, integer, rows
from ..power_review.common import sha256

RATE = 48_000
FPS = 24
STEP = RATE // FPS
ATTACK = 480  # 10 ms before the voice
RELEASE = 960  # 20 ms after the voice, combined ramps fit one empty frame
PCM_GUID = bytes.fromhex("0100000000001000800000aa00389b71")


def _pcm(raw: bytes, seconds: int, channels: int) -> tuple[memoryview, int]:
    """Pass only validated linear PCM to FFmpeg, never container metadata or URLs."""
    bits = 24 if channels == 2 else 16
    check(
        type(raw) is bytes
        and 44 <= len(raw) <= seconds * 288_000 + 1_048_576
        and raw[:4] == b"RIFF"
        and int.from_bytes(raw[4:8], "little") == len(raw) - 8
        and raw[8:12] == b"WAVE",
        "WAV 文件截断或格式错误",
    )
    fmt = pcm = None
    view = memoryview(raw)
    pos = 12
    count = 0
    while pos < len(raw):
        count += 1
        check(pos + 8 <= len(raw) and count <= 256, "WAV 区块异常")
        key, size = struct.unpack_from("<4sI", raw, pos)
        pos += 8
        end = pos + size
        pos = end + size % 2
        check(pos <= len(raw), "WAV 区块截断")
        if key == b"fmt ":
            check(fmt is None and size >= 16, "WAV 格式区块异常")
            fmt = view[end - size : end]
        elif key == b"data":
            check(pcm is None and fmt is not None, "WAV 音频区块异常")
            pcm = view[end - size : end]
    check(fmt is not None and pcm is not None, "WAV 缺少音频")
    codec, ch, rate, byte_rate, stride, width = struct.unpack_from("<HHIIHH", fmt)
    if codec == 0xFFFE:
        check(
            len(fmt) == 40
            and struct.unpack_from("<HH", fmt, 16) == (22, bits)
            and fmt[24:40] == PCM_GUID
            and int.from_bytes(fmt[20:24], "little") in (0, 3 if channels == 2 else 4),
            "WAV 扩展格式或声道布局不支持",
        )
    else:
        check(codec == 1, "需要线性 PCM")
    check(
        ch == channels
        and width == bits
        and stride == channels * bits // 8
        and byte_rate == rate * stride
        and (rate == RATE if channels == 2 else 8000 <= rate <= 96000),
        "配乐需 48 kHz 双声道 PCM24，原声需 8–96 kHz 单声道 PCM16",
    )
    check(len(pcm) == seconds * rate * stride, "音轨样点数与计划时长不符")
    return pcm, rate


def _input(fmt: str, rate: int, channels: int, source: Path | str) -> list[str]:
    return ["-f", fmt, "-ar", str(rate), "-ac", str(channels), "-i", str(source)]


def _run(args: list[str], source: memoryview | None = None):
    try:
        return subprocess.run(
            ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-xerror", *args],
            input=source,
            capture_output=True,
            check=True,
            timeout=90,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("本机 FFmpeg 配乐处理失败或超时") from exc


def _inspect(raw: bytes, seconds: int, channels: int) -> tuple[memoryview, dict]:
    integer(seconds, 10, 180)
    pcm, rate = _pcm(raw, seconds, channels)
    bits = 24 if channels == 2 else 16
    result = _run(
        [
            "-v",
            "info",
            *_input(f"s{bits}le", rate, channels, "pipe:0"),
            "-af",
            (
                "astats=reset=0:measure_perchannel=Peak_level:"
                "measure_overall=Peak_level+Number_of_samples,loudnorm=print_format=json"
            ),
            "-f",
            "null",
            "-",
        ],
        pcm,
    )
    logs = result.stderr.decode(errors="replace")
    try:
        levels = json.loads(re.findall(r'\{\s*"input_i".*?\}', logs, re.DOTALL)[-1])
        lufs, dbtp = float(levels["input_i"]), float(levels["input_tp"])
        peaks = [float(s) for s in re.findall(r"Peak level dB:\s*(\S+)", logs)]
        samples = int(re.findall(r"Number of samples:\s*(\d+)", logs)[-1])
    except (IndexError, KeyError, ValueError, TypeError) as exc:
        raise ValueError("未取得完整响度和样点测量") from exc
    check(samples == seconds * rate and len(peaks) == channels + 1, "音频测量不完整")
    check(
        all(math.isfinite(x) for x in [lufs, dbtp, *peaks])
        and lufs >= -60
        and min(peaks) >= -70,
        "音轨或声道静音、音量过低",
    )
    check(max(peaks) < -0.001 and dbtp <= 0, "检测到削波或真峰过载")
    return pcm, {
        "sha256": sha256(raw),
        "pcm_sha256": sha256(pcm),
        "seconds": seconds,
        "sample_rate": rate,
        "channels": channels,
        "bits": bits,
        "samples": samples,
        "lufs": lufs,
        "dbtp": dbtp,
        "sample_peak_db": max(peaks),
    }


def inspect_music(music: bytes, seconds: int) -> dict:
    """Verify the complete stereo PCM source, without remixing it."""
    return _inspect(music, seconds, 2)[1]


def _windows(plan: dict, dialogue: bytes, music: bytes):
    check(
        type(plan) is dict and type(dialogue) is bytes and type(music) is bytes,
        "混音输入错误",
    )
    check(type(plan.get("fps")) is int and plan["fps"] == FPS, "混音仅支持 24 fps")
    frames = integer(plan.get("frames"), FPS * 10, FPS * 180)
    check(frames % FPS == 0, "当前配乐仅支持整秒片段")
    score = plan.get("music")
    check(
        type(score) is dict
        and score.get("origin") == "local"
        and type(score.get("grant_digest")) is str
        and re.fullmatch(r"[0-9a-f]{64}", score["grant_digest"]),
        "需要经过授权检查的本地配乐计划",
    )
    check(plan.get("dialogue") == sha256(dialogue), "对白底轨已改变")
    check(score.get("source") == sha256(music), "配乐底轨已改变")
    gains = rows(score.get("gain_db"), 0, 1000)
    check(len(gains) % 2 == 0, "缺少闪避终点")
    spans = []
    previous = -1
    for i in range(0, len(gains), 2):
        start, db = rows(gains[i], 2, 2)
        end, restore = rows(gains[i + 1], 2, 2)
        integer(start, previous + 1, frames - 1)
        previous = integer(end, start + 1, frames)
        integer(restore, 0, 0)
        spans.append((start, end, integer(db, -48, 0)))
    return spans


def _envelope(stream: BinaryIO, samples: int, spans: list) -> None:
    """Bounded float envelope independent of the decoder's variable frame size."""

    def hold(value, count):
        frame = struct.pack("<f", value)
        stream.writelines(
            frame * min(count - offset, RATE) for offset in range(0, count, RATE)
        )

    def ramp(start, end, length):
        stream.write(
            struct.pack(
                f"<{length}f",
                *(start + (end - start) * (i + 1) / length for i in range(length)),
            )
        )

    cursor = 0
    for a, b, drop in spans:
        start, end = a * STEP, b * STEP
        value = 10 ** (drop / 20)
        if start:
            hold(1, start - ATTACK - cursor)
            ramp(1, value, ATTACK)
        hold(value, end - start)
        cursor = end
        if end < samples:
            ramp(value, 1, RELEASE)
            cursor += RELEASE
    hold(1, samples - cursor)


def mix(dialogue: bytes, music: bytes, plan: dict) -> tuple[bytes, dict]:
    """Return a new stereo preview and its measurements; never rewrite the sources."""
    spans = _windows(plan, dialogue, music)
    seconds = plan["frames"] // FPS
    speech, voice = _inspect(dialogue, seconds, 1)
    bed, track = _inspect(music, seconds, 2)
    rate = voice["sample_rate"]
    for a, b, _ in spans:
        start = (a * rate + FPS - 1) // FPS
        stop = (b * rate + FPS - 1) // FPS
        segment = speech[start * 2 : stop * 2]
        # A residual low bit at the cut cannot certify a dialogue interval.
        check(
            any(abs(v) >= 82 for (v,) in struct.iter_unpack("<h", segment)),
            "标注的对白区间整段静音或接近静音",
        )
    # Keep the music below dialogue even outside ducking spans. A common trim
    # preserves that ratio when both sources reach their true peaks together.
    bed_db = min(0.0, voice["lufs"] - track["lufs"] - 6)
    bound = 10 ** (voice["dbtp"] / 20) + 10 ** ((track["dbtp"] + bed_db) / 20)
    trim_db = min(0.0, -1.1 - 20 * math.log10(bound))
    try:
        with TemporaryDirectory(prefix="ft-score-") as tmp:
            root = Path(tmp)
            (root / "voice").write_bytes(speech)
            (root / "bed").write_bytes(bed)
            with (root / "gain").open("wb") as stream:
                _envelope(stream, track["samples"], spans)
            graph = (
                f"[0:a]aresample={RATE}:osf=flt,pan=stereo|c0=c0|c1=c0[v];"
                "[2:a]pan=stereo|c0=c0|c1=c0[g];"
                f"[1:a][g]amultiply,volume={bed_db:.8f}dB[m];"
                "[v][m]amix=inputs=2:duration=shortest:normalize=0,"
                f"volume={trim_db:.8f}dB[out]"
            )
            output = root / "preview.wav"
            _run(
                [
                    "-v",
                    "error",
                    "-filter_complex_threads",
                    "1",
                    *_input("s16le", rate, 1, root / "voice"),
                    *_input("s24le", RATE, 2, root / "bed"),
                    *_input("f32le", RATE, 1, root / "gain"),
                    "-filter_complex",
                    graph,
                    "-map",
                    "[out]",
                    "-bitexact",
                    "-c:a",
                    "pcm_s24le",
                    str(output),
                ]
            )
            preview = output.read_bytes()
    except OSError as exc:
        raise ValueError("试听临时文件读写失败") from exc
    measured = inspect_music(preview, seconds)
    check(measured["dbtp"] <= -1.0, "试听混音真峰余量不足")
    return preview, {
        **measured,
        "dialogue_sha256": voice["sha256"],
        "music_sha256": track["sha256"],
        "grant_digest": plan["music"]["grant_digest"],
        "music_gain_db": bed_db,
        "master_trim_db": trim_db,
        "gain_db": plan["music"]["gain_db"],
        "attack_ms": ATTACK * 1000 // RATE,
        "release_ms": RELEASE * 1000 // RATE,
        "music_reviewed": False,
    }
