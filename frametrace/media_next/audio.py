"""Offline speech window editing and full decode for bounded local MOV proofs."""

import io
import json
import math
import re
import subprocess
import wave
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from ..advisor.datafilm import (
    boolean,
    check,
    checksum,
    choice,
    code,
    film_anchor,
    film_dubbing,
    fps,
    index,
    integer,
    nearest,
    num,
    rows,
    text,
)
from ..power_review.common import artifact, binary, sha256, wave_data
from ..voice_checks.rights import RATE, inspect


def dialogue(d):
    # Batches are bounded separately from programme duration. Preserve cue IDs
    # across chunks and never fabricate word marks from sentence-level returns.
    track = bytearray()
    original = bytearray()
    report = []
    spans = []
    ids = set()
    timing = []
    f = fps(d)
    for batch in rows(d["batches"], 1, 20):
        output = inspect(batch)
        clean = inspect(
            {
                "assets": batch["assets"],
                "cues": [{**c, "choose": c["original"]} for c in batch["cues"]],
            }
        )
        offset = len(track) // 2
        check(offset + output["sample_count"] <= RATE * 180, "请按三分钟拆分")
        for buf, result in ((track, output), (original, clean)):
            chunk = binary(result["artifacts"][0]["base64"], 3_000_100)
            with wave.open(io.BytesIO(chunk), "rb") as reader:
                check(reader.getnframes() == result["sample_count"], "段长不符")
                buf.extend(reader.readframes(result["sample_count"]))
        for c, item in zip(batch["cues"], output["manifest"], strict=True):
            k = code(c["id"])
            check(k not in ids, "跨段重复句号")
            ids.add(k)
            a, b = offset + c["start"], offset + c["end"]
            meta = d["timing"][item["take"]]
            kind = choice(meta["granularity"], ("sentence", "word", "phoneme"))
            last = 0
            marks = []
            for mark in rows(meta["marks"], 0, 500):
                begin = integer(mark["start"], last, item["samples"] - 1)
                last = integer(mark["end"], begin + 1, item["samples"])
                marks.append(
                    {"label": text(mark["label"]), "range": [a + begin, a + last]}
                )
            check((kind == "sentence") == (not marks), "粒度与原生时码矛盾")
            timing.append(
                {
                    "id": k,
                    "start": nearest(a * f / RATE),
                    "end": nearest(b * f / RATE),
                    "zh": c["line"],
                    "en": text(d["en"][k], 350),
                }
            )
            if c["original"] == c["choose"]:
                check(
                    track[a * 2 : b * 2] == original[a * 2 : b * 2],
                    "未改句样点发生变化",
                )
            else:
                spans.append(k)
            report.append(
                {
                    **item,
                    "window": [a, b],
                    "granularity": kind,
                    "marks": marks,
                    "before": sha256(original[a * 2 : b * 2]),
                    "after": sha256(track[a * 2 : b * 2]),
                }
            )
    check(d["terms"] and set(d["en"]) == ids, "请提供术语与逐句译文")
    result = film_dubbing(
        {
            "cues": timing,
            "terms": d["terms"],
            "fps": d["fps"],
            "frames": nearest(len(track) // 2 * f / RATE),
        }
    )
    files = [
        artifact(key + ".srt", "application/x-subrip", value)
        for key, value in result["srt"].items()
    ]
    files.append(artifact("edited.wav", "audio/wav", wave_data(track, RATE)))
    return {
        "issues": [],
        "changed": spans,
        "takes": result["takes"],
        "relisten": result["retake"],
        "samples": len(track) // 2,
        "before": sha256(original),
        "after": sha256(track),
        "manifest": report,
        "warning": output["warning"],
        "artifacts": files,
    }


def align(d):
    hz = integer(d["hz"], 8000, 384000)
    frames = integer(d["frames"], 1)
    words = index(d["words"])
    source = choice(d["source"], ("native", "forced"))

    def project(key):
        return film_anchor(
            {
                "hz": hz,
                "frames": frames,
                "fps": d["fps"],
                "tolerance": 1,
                "words": [
                    dict(
                        w,
                        sample=w.get("correction", w[source])
                        if key == "effective"
                        else w[key],
                    )
                    for w in words.values()
                ],
            }
        )["anchors"]

    manual = project("manual")
    out = project("effective")
    tables = {mode: project(mode) for mode in ("native", "forced")}
    event = []
    errors = []
    for i, (k, w) in enumerate(words.items()):
        if "correction" in w:
            text(w["reviewer"])
        diff = w.get("correction", w[source]) - w["manual"]
        errors.append(abs(diff))
        check(code(w["event"]) not in event, "事件重复，请按出现次数绑定")
        event.append(w["event"])
        out[i].update(
            event=w["event"],
            original=w[source],
            correction=w.get("correction"),
            manual=w["manual"],
            sample_error=diff,
            manual_shift=manual[i]["shift"],
        )
    p95 = sorted(errors)[math.ceil(0.95 * len(errors)) - 1] * 1000 / hz
    issues = [
        w["id"] + " 动作帧差" for w in out if w["review"] or abs(w["manual_shift"]) > 1
    ]
    if p95 > 80:
        issues.append("词首误差超限")
    return {
        "issues": issues,
        "p95_ms": p95,
        "proposal": out,
        "channels": tables,
        "active": "original" if issues else "proposal",
        "listen": [
            w["id"]
            for w in out
            if abs(w["sample_error"]) * 1000 > 80 * hz
            or w["review"]
            or abs(w["manual_shift"]) > 1
        ],
    }


def _execute(args):
    try:
        result = subprocess.run(
            args, check=False, stdin=subprocess.DEVNULL, capture_output=True, timeout=30
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ValueError("本机需要 FFmpeg 与 ffprobe，或请缩短片段") from e
    check(not result.returncode, "媒体探测或解码失败，请保留源件")
    return result


@lru_cache(maxsize=1)
def _diagnostic():
    """One second of aperiodic, low level diagnostic noise. Contains no music."""
    import random

    values = random.Random(69)
    raw = b"".join(
        values.randint(-2000, 2000).to_bytes(2, "little", signed=True)
        for _ in range(RATE)
    )
    with TemporaryDirectory() as tmp:
        wav = Path(tmp) / "diagnostic.wav"
        wav.write_bytes(wave_data(raw, RATE))
        mov = Path(tmp) / "check.mov"
        _execute(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "lavfi",
                "-i",
                "color=gray:s=96x54:r=24:d=1",
                "-i",
                str(wav),
                "-c:v",
                "mpeg4",
                "-threads",
                "1",
                "-ac",
                "2",
                "-c:a",
                "pcm_s16le",
                str(mov),
            ]
        )
        return mov.read_bytes()


def master(d):
    from fractions import Fraction

    raw = _diagnostic() if d["file"] == "diagnostic" else binary(d["file"], 24_000_000)
    check(raw[4:8] == b"ftyp", "需 MOV / MP4 文件")
    expected_mix = d.get("mix_pcm_sha256", "")
    if expected_mix != "":
        check(type(expected_mix) is str, "混音样点摘要须为字符串")
        checksum(expected_mix)
    expected = d["contract"]
    silent = boolean(expected["silent"])
    issues = []
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "proof.mov"
        path.write_bytes(raw)
        # MOV external data references disabled. Only parse the supplied container.
        opts = [
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-enable_drefs",
            "0",
            "-use_absolute_path",
            "0",
            "-max_streams",
            "8",
        ]
        probe = _execute(
            [
                "ffprobe",
                "-v",
                "error",
                *opts,
                "-show_entries",
                "stream=index,codec_type,codec_name,channels,sample_rate,width,height,duration,start_time,avg_frame_rate,nb_frames",
                "-of",
                "json",
                str(path),
            ]
        )
        check(not probe.stderr, "容器探测异常")
        streams = json.loads(probe.stdout)["streams"]
        (video,) = [s for s in streams if s["codec_type"] == "video"]
        audios = [s for s in streams if s["codec_type"] == "audio"]
        check(
            len(audios) <= 1 and len(streams) == 1 + len(audios),
            "仅支持单视频与至多一条混音轨",
        )
        check(
            video["width"] * video["height"] <= 4096 * 2160
            and 0 < float(video["duration"]) <= 180,
            "请分段校验",
        )
        check(video["codec_name"] in ("mpeg4", "h264", "hevc", "prores"), "编码不支持")
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-xerror",
            "-v",
            "info",
            "-nostats",
            "-progress",
            "pipe:1",
            "-threads",
            "2",
            *opts,
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-fps_mode",
            "passthrough",
        ]
        if audios:
            cmd += [
                "-map",
                "0:a:0",
                "-af",
                "astats=metadata=0:reset=0,loudnorm=print_format=json",
            ]
        decoded = _execute(cmd + ["-f", "null", "-"])
        logs = decoded.stderr.decode(errors="replace")
        total = int(re.findall(rb"^frame=\s*(\d+)", decoded.stdout, re.MULTILINE)[-1])
        for key in ("width", "height"):
            if video[key] != integer(expected[key], 1, 8192):
                issues.append(key)
        if video["codec_name"] != code(expected["codec"]):
            issues.append("codec")
        if Fraction(video["avg_frame_rate"]) != fps(expected):
            issues.append("fps")
        if total != integer(expected["frames"], 1) or total != int(
            video.get("nb_frames", total)
        ):
            issues.append("frames")
        info = {}
        actual_mix = None
        if expected_mix:
            # Exact equality only for a preserved PCM stream. Decoding a lossy
            # mix to PCM cannot prove that the approved samples were kept.
            if (
                not audios
                or silent
                or audios[0]["codec_name"] != "pcm_s24le"
                or audios[0]["channels"] != 2
                or audios[0]["sample_rate"] != "48000"
            ):
                issues.append("mix_format")
            else:
                samples = _execute(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-nostdin",
                        "-xerror",
                        *opts,
                        "-i",
                        str(path),
                        "-map",
                        "0:a:0",
                        "-c:a",
                        "copy",
                        "-f",
                        "s24le",
                        "pipe:1",
                    ]
                )
                actual_mix = sha256(samples.stdout)
                if actual_mix != expected_mix:
                    issues.append("mix_pcm_sha256")
        if bool(audios) == silent:
            issues.append("audio")
        if audios:
            audio = audios[0]
            for label in ("channels", "sample_rate"):
                if int(audio[label]) != integer(expected[label], 1, 384000):
                    issues.append(label)
            loud = json.loads(re.findall(r'\{\s*"input_i".*?\}', logs, re.DOTALL)[-1])
            peak = float(re.findall(r"Peak level dB: ([-\w.]+)", logs)[-1])
            integrated = float(loud["input_i"])
            true_peak = float(loud["input_tp"])

            def end(s):
                return Fraction(s.get("start_time", "0")) + Fraction(s["duration"])

            drift = float(abs(end(audio) - end(video)) * 1000)
            if drift > num(expected["tail_ms"], 0, 1000):
                issues.append("tail")
            if (
                not math.isfinite(integrated)
                or abs(integrated - num(expected["lufs"], -60, 0)) > 1
            ):
                issues.append("loudness")
            if true_peak > num(expected["dbtp"], -60, 0):
                issues.append("true_peak")
            if peak >= -0.001:
                issues.append("clip_risk")
            info = {
                "lufs": loud["input_i"],
                "dbtp": loud["input_tp"],
                "sample_peak_db": str(peak),
                "tail_ms": drift,
            }
    return {
        "issues": issues,
        "hash": sha256(raw),
        "streams": streams,
        "decoded_frames": total,
        "measurement": info,
        "active": "previous" if issues else "review",
        "music_reviewed": False,
        "mix_pcm_sha256": actual_mix,
        "fixture": d["file"] == "diagnostic",
    }
