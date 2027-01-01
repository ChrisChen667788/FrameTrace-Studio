"""CPU-only integer PCM ingestion. Only the review copy becomes 48 kHz PCM16."""

import io
import json
import math
import re
import struct
import subprocess
import sys
import wave
from array import array
from fractions import Fraction
from statistics import mean

from .advisor.cases_core import integer, need, sha
from .power_review.common import sha256, wave_data
from .voice_checks.rights import RATE

CLIP_LIMIT = 30 * 96000 * 2 * 4 + 65536


def frame_window(fps, first, stop):
    """Half-open cue, rounded once per absolute edge, including shared cuts."""
    if type(fps) is str:
        need(re.fullmatch(r"[1-9][0-9]{0,6}/[1-9][0-9]{0,6}", fps), "请用精确帧率分数")
        rate = Fraction(fps)
        need(1 <= rate <= 120, "帧率须在 1 至 120 之间")
    else:
        rate = integer(fps, 1, 120)
        need(RATE % rate == 0, "非整除帧率请显式使用分数，如 30000/1001")
    limit = int(600 * rate)
    a = integer(first, 0, limit - 1)
    b = integer(stop, a + 1, limit)
    need(rate <= 2 * (b - a) and b - a <= 20 * rate, "句窗需在 0.5 至 20 秒之间")
    n, d = rate.numerator, rate.denominator
    return [(2 * frame * RATE * d + n) // (2 * n) for frame in (a, b)]


def _validate_chunks(data, hz, channels, width):
    # wave rounds partial sample bits and silently floors incomplete frames.
    end = int.from_bytes(data[4:8], "little") + 8
    need(end == len(data), "WAV 长度不符")
    pos = 12
    fmt = False
    block = width * channels
    while pos + 8 <= end:
        kind, size = struct.unpack_from("<4sI", data, pos)
        pos += 8
        need(size <= end - pos, "样本截断")
        if kind == b"fmt ":
            need(not fmt and size >= 16, "无效 PCM 描述")
            tag, _, _, speed, align, bits = struct.unpack_from("<HHIIHH", data, pos)
            need(
                (speed, align, bits) == (hz * block, block, width * 8),
                "位深或块对齐错误",
            )
            if tag == 0xFFFE:
                need(
                    size >= 40 and struct.unpack_from("<H", data, pos + 18)[0] == bits,
                    "无效的 PCM 有效位数",
                )
            fmt = True
        if kind == b"data":
            need(fmt and size % block == 0, "样本未对齐")
            return
        pos += size + size % 2
    raise ValueError("缺少 WAV 音频块")


def _input(data, *, stem=False, wide=False):
    limit = 600 if stem else 30
    need(
        isinstance(data, bytes)
        and 44 < len(data) <= (limit * 384000 + 65536 if stem else CLIP_LIMIT),
        "WAV 文件过大或为空",
    )
    try:
        with wave.open(io.BytesIO(data)) as stream:
            hz = integer(stream.getframerate(), 16000, 96000)
            channels = integer(stream.getnchannels(), 1, 2)
            width = stream.getsampwidth()
            need(
                stream.getcomptype() == "NONE"
                and width in ((2, 3, 4) if wide else (2,)),
                "仅支持整型 PCM16/24/32" if wide else "仅支持 PCM16",
            )
            _validate_chunks(data, hz, channels, width)
            need(not stem or hz == RATE, "底稿必须为 48 kHz")
            length = integer(stream.getnframes(), 1, hz * limit)
            pcm = stream.readframes(length)
            need(len(pcm) == width * channels * length, "样本截断")
            return hz, channels, pcm, width
    except (wave.Error, EOFError, struct.error) as e:
        raise ValueError("无效 WAV") from e


def unpack(data, *, stem=False):
    return _input(data, stem=stem)[:3]


def _check_peak(pcm, width):
    if width == 2:
        native = _read(pcm)
        full, step = 32768, 1
    else:
        if width == 3:
            # Left-align 24 signed bits in a signed word, preserving the sign.
            aligned = bytearray(4 * (len(pcm) // 3))
            for i in range(3):
                aligned[i + 1 :: 4] = pcm[i::3]
            pcm = aligned
        native = array("i")
        native.frombytes(pcm)
        if sys.byteorder != "little":
            native.byteswap()
        full, step = 1 << 31, 1 << (8 * (4 - width))
    need(max(native) < full - step and min(native) > -full, "源样点削顶")


def _read(pcm):
    a = array("h")
    a.frombytes(pcm)
    if sys.byteorder != "little":
        a.byteswap()
    return a


def _raw(samples):
    a = array("h", samples)
    if sys.byteorder != "little":
        a.byteswap()
    return a.tobytes()


def _ffmpeg(pcm, rate, channels, args, *, width=2):
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-f",
            f"s{8 * width}le",
            "-ar",
            str(rate),
            "-ac",
            str(channels),
            "-i",
            "pipe:0",
            *args,
        ],
        capture_output=True,
        check=True,
        input=pcm,
        timeout=12,
    )
    return result


def meter(pcm):
    log = _ffmpeg(
        pcm,
        RATE,
        1,
        ["-af", "loudnorm=I=-23:TP=-1.5:LRA=7:print_format=json", "-f", "null", "-"],
    ).stderr.decode()
    raw = json.loads(log[log.rindex("{") : log.rindex("}") + 1])
    value = {
        k: float(raw[key]) for k, key in [("lufs", "input_i"), ("dbtp", "input_tp")]
    }
    need(all(map(math.isfinite, value.values())), "响度不可用")
    return value


def standardize(wav, window):
    """Listen at equal integrated loudness, never stretch to fit or limit peaks."""
    window = integer(window, 24000, 20 * RATE)
    rate, channels, src, width = _input(wav, wide=True)
    _check_peak(src, width)
    frames = len(src) // (width * channels)
    mono = (
        src
        if (rate, channels, width) == (RATE, 1, 2)
        else _ffmpeg(
            src,
            rate,
            channels,
            ["-ar", str(RATE), "-ac", "1", "-f", "s16le", "pipe:1"],
            width=width,
        ).stdout
    )
    y = _read(mono)
    need(abs(len(y) * rate - frames * RATE) <= rate, "重采样长度异常")
    # Energy edges are not phoneme boundaries. Keep 30 ms of available handles.
    step = 480
    active = []
    for pos in range(0, len(y), step):
        block = y[pos : pos + step]
        if sum(i * i for i in block) >= len(block) * 185**2:
            active.append(pos)
    need(len(active) >= 30, "静音、相消或录音过短")
    start = max(0, active[0] - 3 * step)
    end = min(len(y), active[-1] + 4 * step)
    need(end - start <= window, "超出句窗，需重录或重排时间线")
    y = y[start:end]
    need(max(y) < 32767 and min(y) > -32768, "重采样削顶")
    need(abs(mean(y)) < 1000, "录音直流偏移异常")
    before = meter(_raw(y))
    gain = -23 - before["lufs"]
    need(
        abs(gain) <= 24 and before["dbtp"] + gain <= -1.5,
        "请重新录制，调平将超峰值或增益上限",
    )
    # Two 5 ms fades prevent hard cuts at a nonzero crossing.
    factor = 10 ** (gain / 20)
    cooked = [
        round(sample * factor * min(1, i / 240, (len(y) - 1 - i) / 240))
        for i, sample in enumerate(y)
    ]
    need(max(cooked) < 32767 and min(cooked) > -32768, "增益导致削顶")
    result = _raw(cooked)
    after = meter(result)
    need(
        abs(after["lufs"] + 23) <= 0.5 and after["dbtp"] <= -1.5, "试听电平或真峰值超限"
    )
    standard = wave_data(result, RATE)
    return standard, {
        "input_sha256": sha256(wav),
        "native_rate": rate,
        "native_channels": channels,
        "source_samples": frames,
        **({"native_bits": 8 * width} if width != 2 else {}),
        "review_sha256": sha256(standard),
        "energy_onset_48k": active[0],
        "trim_48k": [start, end],
        "audible_samples": len(active) * step,
        "remaining_samples": window - len(y),
        "gain_db": round(gain, 2),
        "before": before,
        "after": after,
    }


def _cut(stem, interval):
    rate, ch, raw = unpack(stem, stem=True)
    a, b = interval
    pos = integer(a) * ch * 2
    last = integer(b, a + 1) * ch * 2
    need(last <= len(raw), "底稿短于句窗")
    return rate, ch, raw, pos, last


def splice(stem, expected, interval, voice):
    need(sha256(stem) == sha(expected), "底稿不匹配")
    rate, ch, raw, pos, last = _cut(stem, interval)
    hz, count, take = unpack(voice)
    need(
        (hz, count) == (RATE, 1) and len(take) * ch <= last - pos,
        "候选声道或时长不匹配",
    )
    # Never mutate a master or remove unrelated RIFF chunks. A reversible splice
    # requires a canonical PCM-only stem, not a full mix or a production master.
    body = len(stem) - len(raw)
    need(
        body >= 44 and stem[body:] == raw and stem[body - 8 : body - 4] == b"data",
        "需要无尾置元数据的独立旁白干轨",
    )
    edges = [raw[max(0, pos - 240 * ch * 2) : pos], raw[last : last + 240 * ch * 2]]
    need(
        all(not edge or max(map(abs, _read(edge))) < 185 for edge in edges),
        "句窗外触及相邻有声区",
    )
    mono = _read(take)
    need(mono[0] == mono[-1] == 0, "候选须完成边缘淡入淡出")
    insert = take if ch == 1 else _raw(v for x in mono for v in (x, x))
    out = stem[: body + pos] + insert.ljust(last - pos, b"\0") + stem[body + last :]
    undo = raw[pos:last]
    return (
        out,
        undo,
        {
            "source": expected,
            "output": sha256(out),
            "undo": sha256(undo),
            "window": list(interval),
            "take": sha256(voice),
            "rate": rate,
            "channels": ch,
            "signed_off": False,
        },
    )


def rollback(edited, undo, record):
    need(
        sha256(edited) == record["output"] and sha256(undo) == record["undo"],
        "当前版本或回退数据已变化",
    )
    _, _, raw, a, b = _cut(edited, record["window"])
    need(len(undo) == b - a, "回退长度不匹配")
    h = len(edited) - len(raw)
    repaired = edited[: h + a] + undo + edited[h + b :]
    need(sha256(repaired) == record["source"], "回退未恢复原文件")
    return repaired
