"""Offline A/B replay. This measures software seeks, not browser paint or lip sync."""

import itertools
import json
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from math import ceil, isfinite

from .cg_gate import check
from .media_next.local import MOV, local_file, sha


def distribution(samples):
    check(samples and all(isfinite(n) and n >= 0 for n in samples), "缺少有效耗时")
    values = sorted(samples)
    return {
        f"p{p}_ms": round(values[ceil(len(values) * p / 100) - 1], 3)
        for p in (50, 95, 99)
    }


def packet_clock(meta):
    streams = meta["streams"]
    (video,) = (s for s in streams if s["codec_type"] == "video")
    (audio,) = (s for s in streams if s["codec_type"] == "audio")

    def bounds(s):
        tick = Fraction(s["time_base"])
        check(tick > 0 and s["duration_ts"] > 0, "时间基或轨长无效")
        times = sorted(
            (p["pts"], p["duration"])
            for p in meta["packets"]
            if p["stream_index"] == s["index"]
        )
        check(
            times and all(type(a) is type(b) is int and b > 0 for a, b in times),
            "缺失时间戳",
        )
        check(len(times) == int(s["nb_frames"]), "包数量与流信息不一致")
        start = s["start_pts"]
        end = start + s["duration_ts"]
        # Allow encoder priming before the declared track range, never a hole inside.
        check(
            times[0][0] <= start and times[-1][0] + times[-1][1] >= end,
            "首尾样本覆盖不足",
        )
        gaps = [
            (b - a - d) * tick
            for (a, d), (b, _) in itertools.pairwise(times)
            if b >= start and a < end
        ]
        check(all(g == 0 for g in gaps), "音画包断裂或时戳重叠")
        return start * tick, end * tick, times, tick

    a, b, frames, tick = bounds(video)
    c, d, pcm, _ = bounds(audio)
    fps = Fraction(video["r_frame_rate"])
    check(
        1 <= fps <= 240
        and a == 0
        and all(abs(t * tick - i / fps) < tick for i, (t, _) in enumerate(frames))
        and abs(b - len(frames) / fps) < tick,
        "需从零起始的恒定帧率片源",
    )
    offsets = [c - a, d - b]
    return {
        "fps": str(fps),
        "frames": len(frames),
        "audio_packets": len(pcm),
        "codec": video["codec_name"],
        "audio_codec": audio["codec_name"],
        "size": [video["width"], video["height"]],
        "duration": float(b),
        "offset_ms": [float(x * 1000) for x in offsets],
        "max_edge_drift_frames": float(max(map(abs, offsets)) * fps),
    }


def probe(src):
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            *MOV,
            "-show_entries",
            "stream=index,codec_type,codec_name,r_frame_rate,time_base,start_pts,duration_ts,nb_frames,width,height:packet=stream_index,pts,duration",
            "-of",
            "json",
            str(src),
        ],
        check=True,
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=240,
    )
    check(not result.stderr.strip(), "探测器报告解码异常")
    return packet_clock(json.loads(result.stdout))


def seek(path, stamp, fps):
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-nostats",
            "-hide_banner",
            "-loglevel",
            "info",
            "-xerror",
            "-hwaccel",
            "none",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-copyts",
            "-ss",
            f"{float(stamp):.9f}",
            *MOV,
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-vf",
            "showinfo=checksum=0",
            "-frames:v",
            "1",
            "-an",
            "-f",
            "null",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=45,
    )
    messages = result.stderr.decode(errors="replace")
    m = re.search(r"\bn:\s*0\s+pts:\s*(-?\d+)", messages)
    base = re.search(r"config in time_base:\s*(\d+/\d+)", messages)
    check(m and base, "未能回读目标帧")
    decoded = Fraction(base[1]) * int(m[1])
    check(abs(decoded - stamp) * fps < Fraction(1, 2), "远跳落错帧")
    return str(decoded)


def replay(paths, attempts=20):
    files = [local_file(p) for p in paths]
    check(
        len(files) == 2 and type(attempts) is int and 6 <= attempts <= 100,
        "需两条片源和 6–100 次跳转",
    )
    pins = list(map(sha, files))
    check(len(set(pins)) == 2, "双路需要不同片源")
    videos = list(map(probe, files))
    fps = Fraction(videos[0]["fps"])
    count = videos[0]["frames"]
    check(
        videos[1]["frames"] == count
        and Fraction(videos[1]["fps"]) == fps
        and count >= attempts,
        "片源时基不同或试片过短",
    )
    targets = []
    for i in range(attempts):
        offset = (i // 2) * count // attempts
        targets.append(offset if i % 2 == 0 else count - 1 - offset)
    report = {
        "sources": [dict(m, sha256=pin) for m, pin in zip(videos, pins, strict=True)],
        "results": {},
        "signed_off": False,
        "audio_content_checked": False,
        "scope": "cpu_seek_and_packet_clocks",
    }
    with ThreadPoolExecutor(max_workers=2) as workers:
        for name in ("alternating", "pair"):
            elapsed = []
            rows = []
            for i, t in enumerate(targets):
                ids = [i % 2] if name == "alternating" else [0, 1]
                start = time.monotonic_ns()
                pending = [workers.submit(seek, files[k], t / fps, fps) for k in ids]
                stamp = [f.result() for f in pending]
                elapsed.append((time.monotonic_ns() - start) / 1e6)
                rows.append(
                    {
                        "frame": t + 1,
                        "sources": ids,
                        "decoded": stamp,
                        "ms": round(elapsed[-1], 3),
                    }
                )
            report["results"][name] = {**distribution(elapsed), "jumps": rows}
    check(list(map(sha, files)) == pins, "核查期间片源改变")
    return report


def mix_check(folder, policy):
    """A 100 ms energy mask is an intelligibility warning, not a listening verdict."""
    import wave

    import numpy as np

    from .cg_sound_mix import meter, read_pcm

    keys = {
        "lufs",
        "tolerance_lu",
        "true_peak_db",
        "min_margin_db",
        "speech_gate_db",
        "window_ms",
        "background",
    }
    check(type(policy) is dict and set(policy) == keys, "需完整交付配置")
    for k, (lo, hi) in {
        "lufs": (-70, 0),
        "tolerance_lu": (0, 5),
        "true_peak_db": (-30, 0),
        "min_margin_db": (0, 60),
        "speech_gate_db": (-80, -5),
    }.items():
        check(type(policy[k]) in (float, int) and lo <= policy[k] <= hi, "混音阈值无效")
    width = policy["window_ms"]
    check(type(width) is int and width in (50, 100, 200, 400), "无效窗口")
    back = policy["background"]
    check(
        type(back) is list
        and back
        and all(k in ("plant", "impacts", "music") for k in back)
        and len(back) == len(set(back)),
        "分轨名称重复或无效",
    )
    paths = {k: local_file(folder / (k + ".wav")) for k in ["mix", "narration", *back]}
    pins = {k: sha(p) for k, p in paths.items()}
    with wave.open(str(paths["mix"]), "rb") as fp:
        n = fp.getnframes()
    check(0 < n <= 48000 * 180, "分轨超时，须拆分")
    stems = {
        k: read_pcm(path, n).astype("float32") / 32768 for k, path in paths.items()
    }
    measurements = meter(stems["mix"])
    loud, peak = measurements["i"], measurements["tp"]
    check(isfinite(loud) and isfinite(peak), "空混音或测量不全")
    check({k: sha(p) for k, p in paths.items()} == pins, "测量期间素材改变")

    def rms(v):
        return float(10 * np.log10(max(1e-14, np.mean(v * v))))

    noise = sum(stems[k] for k in back)
    risks = []
    active = 0
    for start in range(0, n, width * 48):
        area = slice(start, start + width * 48)
        speech = rms(stems["narration"][area])
        if speech < policy["speech_gate_db"]:
            continue
        active += 1
        delta = speech - rms(noise[area])
        if delta < policy["min_margin_db"]:
            risks.append(
                {
                    "ms": start // 48,
                    "margin_db": round(delta, 3),
                    "roles": {k: round(rms(stems[k][area]), 2) for k in back},
                }
            )
    issues = []
    if abs(loud - policy["lufs"]) > policy["tolerance_lu"]:
        issues.append("loudness")
    if peak > policy["true_peak_db"]:
        issues.append("peak")
    if risks or not active:
        issues.append("masking")
    return {
        "policy": policy,
        "sources": pins,
        "lufs": loud,
        "true_peak_db": peak,
        "active_windows": active,
        "risks": risks,
        "issues": issues,
        "signed_off": False,
        "listened": False,
    }


def attenuation(n, report, limit_db):
    """A bounded envelope with smooth adjacent windows, a 1-window attack and 2-window release."""
    import numpy as np

    check(
        type(limit_db) in (float, int) and 0 < limit_db <= 24,
        "背景压低上限须在 0 至 24 dB 之间",
    )
    width = report["policy"]["window_ms"] * 48
    cells = (n + width - 1) // width
    reduction = np.zeros(cells, dtype=float)
    for issue in report["risks"]:
        i = issue["ms"] * 48 // width
        reduction[i] = min(
            limit_db,
            max(0, report["policy"]["min_margin_db"] - issue["margin_db"] + 0.5),
        )
    # Keep attenuation constant throughout flagged windows. Ramp before and after.
    nodes = np.maximum(np.r_[0, reduction], np.r_[reduction, 0])
    nodes[1:] = np.maximum(nodes[1:], nodes[:-1] * 0.5)
    envelope = np.empty(n, dtype=np.float32)
    phase = np.arange(width) / width
    fade = (1 - np.cos(np.pi * phase)) / 2
    for i in range(cells):
        segment = envelope[i * width : (i + 1) * width]
        segment[:] = 10 ** (
            -(nodes[i] + (nodes[i + 1] - nodes[i]) * fade[: len(segment)]) / 20
        )
    return envelope


def preview(folder, policy, out, limit_db):
    """Design a separate candidate. Never replace or auto-select an input."""
    import wave

    import numpy as np

    from .cg_sound_mix import meter, read_pcm, write_pcm

    before = mix_check(folder, policy)
    with wave.open(str(folder / "mix.wav"), "rb") as f:
        n = f.getnframes()
    tracks = {
        k: read_pcm(folder / (k + ".wav"), n).astype("float32") / 32768
        for k in before["sources"]
    }
    check(
        all(sha(folder / (k + ".wav")) == pin for k, pin in before["sources"].items()),
        "试混前分轨被替换",
    )
    raw = sum(tracks[k] for k in ["narration", *policy["background"]])
    diff = float(np.max(np.abs(raw - tracks["mix"])))
    check(diff <= 4 / 32768, "分轨无法重建原混音，请提供同版素材")
    env = attenuation(n, before, limit_db)
    for role in policy["background"]:
        tracks[role] *= env[:, None]
    tracks["mix"] = sum(tracks[k] for k in ["narration", *policy["background"]])
    measurements = meter(tracks["mix"])
    peak = max(float(np.max(np.abs(t))) for t in tracks.values())
    gain_db = min(
        policy["lufs"] - measurements["i"],
        policy["true_peak_db"] - 0.15 - measurements["tp"],
        float(-20 * np.log10(peak)) - 0.1,
    )
    for k, v in tracks.items():
        write_pcm(out / (k + ".wav"), v * 10 ** (gain_db / 20))
    after = mix_check(out, policy)
    return {
        "before": before,
        "after": after,
        "gain_db": float(gain_db),
        "max_stem_delta_lsb": diff * 32768,
        "max_duck_db": limit_db,
        "issues": after["issues"],
        "listened": False,
        "signed_off": False,
    }


def proxies(paths, dest, attempts=20):
    """Encode compact, time-aligned review files. They have no delivery authority."""
    files = [local_file(p) for p in paths]
    check(len(files) == 2 and files[0] != files[1], "需要两个独立片源")
    certificates = []
    prepared = []
    for index, src in enumerate(files):
        before = sha(src)
        info = probe(src)
        check(
            info["duration"] <= 600 and info["size"][0] >= 640,
            "限 10 分钟、宽度不少于 640 的片源",
        )
        path = dest / f"preview-{index + 1}.mp4"
        started = time.monotonic()
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-threads",
                "1",
                "-filter_threads",
                "1",
                "-hwaccel",
                "none",
                *MOV,
                "-i",
                str(src),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0",
                "-sn",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                "-vf",
                "scale=640:-2:flags=fast_bilinear",
                "-fps_mode",
                "passthrough",
                "-c:v",
                "libx264",
                "-threads",
                "1",
                "-preset",
                "veryfast",
                "-crf",
                "17",
                "-pix_fmt",
                "yuv420p",
                "-g",
                "6",
                "-bf",
                "0",
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                "-n",
                str(path),
            ],
            check=True,
            stdin=subprocess.DEVNULL,
            timeout=1800,
        )
        back = probe(path)
        check(
            before == sha(src)
            and all(
                info[k] == back[k]
                for k in ("fps", "duration", "frames", "audio_packets", "offset_ms")
            ),
            "代理改变时基或源片被替换",
        )
        certificates.append(
            {
                "source": before,
                "source_info": info,
                "proxy": sha(path),
                "bytes": path.stat().st_size,
                "seconds": round(time.monotonic() - started, 3),
                "gop_max": 6,
                "delivery_allowed": False,
            }
        )
        prepared.append(path)
    result = replay(prepared, attempts)
    check(
        [s["sha256"] for s in result["sources"]] == [c["proxy"] for c in certificates],
        "测试期间代理被替换",
    )
    result["proxies"] = certificates
    return result
