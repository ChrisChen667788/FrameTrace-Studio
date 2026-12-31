"""File-backed, local-only review. Never pass web payloads to this module."""

import hashlib
import json
import math
import os
import re
import subprocess
import tempfile
import threading
import wave
from contextlib import ExitStack, closing, contextmanager
from fractions import Fraction
from pathlib import Path

from PIL import Image, ImageChops

from ..advisor.datafilm import boolean, check, checksum, code, integer, num, rows
from ..pipeline_registry.guard import read_json as parse_json
from ..power_review.common import fields
from .picture import Coverage, NearFreeze, Track, maximum
from .visual import rect

MOV = [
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
FF = [
    "ffmpeg",
    "-nostdin",
    "-hide_banner",
    "-nostats",
    "-xerror",
    "-threads",
    "2",
    "-filter_threads",
    "1",
]
MAX_BYTES = 64 * 1024**3


def local_file(path, limit=MAX_BYTES):
    p = Path(path).absolute()
    check(
        p.is_file() and not p.is_symlink() and 0 < p.stat().st_size <= limit,
        f"文件不可用或过大 {p.name}",
    )
    return p.resolve(strict=True)


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def read_json(path):
    return parse_json(local_file(path, 2_000_000).read_bytes())


def save(path, data):
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf8",
    )


@contextmanager
def stage(output):
    """Never replace an existing review or expose a partial failed import."""
    dest = Path(output).absolute()
    check(not os.path.lexists(dest), "请指定未使用的输出目录")
    # Relative references written by Blender must retain the same depth.
    with tempfile.TemporaryDirectory(dir=dest.parent) as parent:
        tmp = Path(parent)
        yield tmp
        check(not os.path.lexists(dest), "输出目录已占用")
        tmp.rename(dest)


def execute(args):
    return subprocess.run(
        args, capture_output=True, stdin=subprocess.DEVNULL, check=True, timeout=7200
    )


def streams(source):
    raw = execute(
        [
            "ffprobe",
            "-v",
            "error",
            *MOV,
            "-show_entries",
            "stream=index,codec_type,codec_name,channels,sample_rate,width,height,duration,start_time,avg_frame_rate,nb_frames,time_base,sample_aspect_ratio,pix_fmt,bits_per_raw_sample,color_transfer,color_primaries,color_space,start_pts:stream_side_data=side_data_type,rotation",
            "-of",
            "json",
            str(source),
        ]
    )
    check(not raw.stderr, "读取媒体失败")
    items = json.loads(raw.stdout)["streams"]
    video = [s for s in items if s["codec_type"] == "video"]
    audio = [s for s in items if s["codec_type"] == "audio"]
    check(
        len(video) == 1 and len(items) == 1 + len(audio), "仅接收单视频与最多七条音轨"
    )
    v = video[0]
    check(
        v.get("sample_aspect_ratio", "1:1") in {"1:1", "N/A"}
        and not any(
            d.get("side_data_type") == "Display Matrix" or d.get("rotation", 0)
            for d in v.get("side_data_list", [])
        ),
        "请先将显示方向及非方形像素烘焙至画面",
    )
    check(
        v["codec_name"] in {"h264", "hevc", "mpeg4", "prores", "mjpeg"}
        and 0 < v["width"] * v["height"] <= 4096 * 2160
        and 0 < float(v["duration"]) <= 7200
        and 1 <= Fraction(v["avg_frame_rate"]) <= 120
        and 0 < int(v["nb_frames"]) <= 864000,
        "视频超出范围",
    )
    for a in audio:
        check(
            a["channels"] in (1, 2)
            and 8000 <= int(a["sample_rate"]) <= 96000
            and 0 < float(a["duration"]) <= 7201,
            "请核对分轨时长、声道和采样率",
        )
    return v, audio


def presentation(source, video):
    # MOV packet order can differ from presentation order (B frames).
    result = execute(
        [
            "ffprobe",
            "-v",
            "error",
            *MOV,
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts",
            "-of",
            "csv=p=0",
            str(source),
        ]
    )
    check(not result.stderr, "时间戳读取失败")
    stamps = sorted(int(p.split(b",")[0]) for p in result.stdout.splitlines() if p)
    fps = Fraction(video["avg_frame_rate"])
    tick = Fraction(video["time_base"])
    check(len(stamps) == int(video["nb_frames"]), "视频时间戳缺失")
    return stamps, tick, first_drift(stamps, tick, fps)


def first_drift(stamps, tick, fps):
    # Compare in integer clock ticks, including half-tick rounding at fractional fps.
    step = 1 / (fps * tick)
    return next(
        (
            i
            for i, p in enumerate(stamps)
            if 2 * abs((p - stamps[0]) * step.denominator - i * step.numerator)
            > step.denominator
            or (i and p == stamps[i - 1])
        ),
        None,
    )


def frame_times(source, video):
    return presentation(source, video)[2]


def decode(source, video):
    width, height = video["width"], video["height"]
    stride = width * height * 3
    args = [
        *FF,
        "-v",
        "error",
        *MOV,
        "-noautorotate",
        "-i",
        str(source),
        "-map",
        "0:v:0",
        "-fps_mode",
        "passthrough",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    ]
    with subprocess.Popen(
        args, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL
    ) as proc:
        timer = threading.Timer(7200, proc.kill)
        timer.start()
        try:
            while raw := proc.stdout.read(stride):
                check(len(raw) == stride, "视频帧截断")
                yield raw
            check(proc.wait() == 0, "视频解码失败")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def color_issue(video):
    # Conversion to RGB8 is only a diagnostic preview for HDR or wide-gamut video.
    if video.get("color_transfer") in {"smpte2084", "arib-std-b67"} or any(
        any(
            tag in d["side_data_type"].lower()
            for tag in ("dovi", "mastering display", "hdr", "content light")
        )
        for d in video.get("side_data_list", [])
    ):
        return "hdr"
    if video.get("color_primaries") in {"bt2020", "smpte431", "smpte432"} or video.get(
        "color_space", ""
    ).startswith("bt2020"):
        return "wide_gamut"
    bits = str(video.get("bits_per_raw_sample", ""))
    if not video.get("pix_fmt") or (
        (
            re.search(r"(9|10|12|14|16)(le|be)$", video["pix_fmt"])
            or (bits.isdecimal() and int(bits) > 8)
        )
        and video.get("color_transfer") in {None, "unknown", "unspecified"}
    ):
        return "unknown_color"
    return None


def reference_frames(reference, pin, source, video, n, fps, drift):
    check(not reference.samefile(source), "不能使用待检母带自身作为参考片")
    check(sha(reference) == checksum(pin), "参考片摘要不符")
    approved, _ = streams(reference)
    check(
        not color_issue(approved)
        and approved["width"] == video["width"]
        and approved["height"] == video["height"]
        and int(approved["nb_frames"]) == int(video["nb_frames"]) == n
        and Fraction(approved["avg_frame_rate"]) == fps
        and int(approved["start_pts"]) * Fraction(approved["time_base"])
        == int(video["start_pts"]) * Fraction(video["time_base"])
        and drift is None
        and frame_times(reference, approved) is None,
        "参考片色彩、画幅、帧数、起点或时基不符",
    )
    return decode(reference, approved)


def visual(source, v, spec, dest, reference=None):
    fields(
        spec,
        "width height frames fps codec motion",
        "protect cuts events tolerance near_freeze protect_track reference_sha256",
    )
    issues = []
    n = integer(spec["frames"], 1, 864000)
    size = (v["width"], v["height"])
    if size != (integer(spec["width"], 1, 8192), integer(spec["height"], 1, 8192)):
        issues.append("resolution")
    if v["codec_name"] != code(spec["codec"]):
        issues.append("codec")
    fps = Fraction(v["avg_frame_rate"])
    target = Fraction(str(spec["fps"]))
    check(1 <= target <= 120, "合同帧率超出范围")
    stamps, tick, drift = presentation(source, v)
    contract_drift = drift
    if fps != target:
        issues.append("fps")
        contract_drift = first_drift(stamps, tick, target)
    if drift is not None:
        issues.append(f"pts@{drift}")
    color = color_issue(v)
    if color:
        issues.append(color)
    motion = boolean(spec["motion"])
    near = None
    if "near_freeze" in spec:
        check(motion, "近似冻结需要开启运动检查")
        near = NearFreeze(spec["near_freeze"], dest)
    tolerance = integer(spec.get("tolerance", 0), 0, 32)
    previous = None
    digest = hashlib.sha256()
    snapshots = set()
    box = mask = heat = track = approved = None
    reference_hash = None
    with ExitStack() as stack:
        coverage = Coverage(
            spec,
            n,
            stack.enter_context((dest / "frames.jsonl").open("w", encoding="utf8")),
            stack.enter_context((dest / "runs.jsonl").open("w", encoding="utf8")),
        )
        if "protect_track" in spec:
            check(
                "protect" not in spec
                and reference is not None
                and "reference_sha256" in spec,
                "跟随保护框须提供独立参考片和摘要，不能与固定框混用",
            )
            track = Track(spec["protect_track"], size, coverage.cuts, n)
            reference = local_file(reference)
            reference_hash = spec["reference_sha256"]
            approved = stack.enter_context(
                closing(
                    reference_frames(
                        reference, reference_hash, source, v, n, fps, drift
                    )
                )
            )
            heat = Image.new("RGB", size)
        elif "protect" in spec:
            check(
                reference is not None and "reference_sha256" not in spec,
                "固定锁区须提供独立 PNG 参考帧",
            )
            reference = local_file(reference, 32_000_000)
            reference_hash = sha(reference)
            with Image.open(reference, formats=["PNG"]) as im:
                check(
                    im.size == size and im.mode == "RGB" and im.n_frames == 1,
                    "参考图与母带不符",
                )
                box = rect(spec["protect"], im)
                mask = im.crop(box)
                heat = Image.new("RGB", mask.size)
        else:
            check(
                reference is None
                and "tolerance" not in spec
                and "reference_sha256" not in spec,
                "未声明锁区",
            )
        frames = stack.enter_context(closing(decode(source, v)))
        for i, raw in enumerate(frames):
            check(i < 864000, "超出帧预算")
            current = hashlib.sha256(raw).digest()
            digest.update(current)
            flags = []
            cut = i in coverage.cuts
            if motion and not cut and previous == current:
                flags.append("freeze")
            im = Image.frombytes("RGB", size, raw)
            if maximum(im) <= 5:
                flags.append("black")
            if track:
                check(i < n, "母带帧数超出跟随保护框范围")
                box = track.at(i)
                raw_ref = next(approved, None)
                check(raw_ref is not None, f"参考片缺帧 F{i}")
                mask = Image.frombytes("RGB", size, raw_ref).crop(box)
            delta = None
            if box:
                diff = ImageChops.difference(mask, im.crop(box))
                if track:
                    heat.paste(ImageChops.lighter(heat.crop(box), diff), box)
                else:
                    heat = ImageChops.lighter(heat, diff)
                delta = maximum(diff)
                if delta > tolerance:
                    flags.append("occlusion")
            for flag in flags:
                if flag not in snapshots:
                    snapshots.add(flag)
                    im.save(dest / f"{flag}-{i}.png")
            rec = {
                "frame": i,
                "ms": round(float(1000 * (stamps[i] - stamps[0]) * tick), 3)
                if i < len(stamps)
                else None,
                "sha256": current.hex(),
                "issues": flags,
                "protect_box": box,
                "max_delta": delta,
            }
            coverage.write(near.observe(rec, im, cut) if near else [rec])
            previous = current
        if near:
            coverage.write(near.flush())
        if track:
            check(next(approved, None) is None, "参考片比母带多帧")
        summary = coverage.finish()
    if coverage.count != n or coverage.count != int(v["nb_frames"]):
        issues.append("frames")
    if heat is not None:
        check(sha(reference) == reference_hash, "检查期间参考文件发生变化")
        heat.save(dest / "occlusion-map.png")
    return {
        **summary,
        "issues": issues + list(coverage.first),
        "coverage_complete": not issues,
        "rgb_sequence_sha256": digest.hexdigest(),
        "protect_checked": heat is not None,
        "reference_sha256": reference_hash,
        "motion_checked": motion,
        "near_freeze_checked": near is not None,
        "first_pts_drift": drift,
        "first_contract_drift": contract_drift,
        "pixel_format": v.get("pix_fmt"),
        "color_transfer": v.get("color_transfer"),
    }


def pcm_digest(path):
    digest = hashlib.sha256()
    with wave.open(str(path), "rb") as f:
        count = 0
        while block := f.readframes(65536):
            digest.update(block)
            count += len(block)
        check(
            count == f.getnframes() * f.getsampwidth() * f.getnchannels(),
            "WAV 样点截断",
        )
        return digest.hexdigest(), f.getnframes(), f.getframerate()


def extract(source, index, meta, target, video, spec, tolerance_ms):
    fields(spec, "role channels rate dbtp", "pcm_sha256 lufs")
    role = code(spec["role"])
    check(
        role
        in {"mix", "music", "dialogue", "effects", "commentary", "alternate", "guide"},
        "分轨角色不支持",
    )
    output = target / (role + ".wav")
    src = [*FF, *MOV, "-i", str(source), "-map", f"0:a:{index}"]
    filters = "astats=reset=0:measure_perchannel=Peak_level:measure_overall=Peak_level+Number_of_samples,loudnorm=print_format=json"
    logs = execute(
        [
            *src,
            "-c:a",
            "pcm_s24le",
            str(output),
            "-map",
            f"0:a:{index}",
            "-af",
            filters,
            "-f",
            "null",
            "-",
        ]
    ).stderr.decode(errors="replace")
    levels = json.loads(re.findall(r'\{\s*"input_i".*?\}', logs, re.DOTALL)[-1])
    loud, peak = float(levels["input_i"]), float(levels["input_tp"])
    peaks = [float(v) for v in re.findall(r"Peak level dB:\s*(\S+)", logs)]
    digest, count, rate = pcm_digest(output)
    check(
        len(peaks) == meta["channels"] + 1
        and count == int(re.findall(r"Number of samples:\s*(\d+)", logs)[-1]),
        "样点或测量不全",
    )
    issues = []
    if meta["channels"] != integer(spec["channels"], 1, 2):
        issues.append("channels")
    if rate != integer(spec["rate"], 8000, 96000):
        issues.append("rate")
    if any(not math.isfinite(v) or v < -70 for v in peaks):
        issues.append("silent_channel")
    if max(peaks) >= -0.001:
        issues.append("clipping")
    if not math.isfinite(peak) or peak > num(spec["dbtp"], -60, 0):
        issues.append("true_peak")
    check(role != "mix" or "lufs" in spec, "混音轨须提供目标响度")
    if "lufs" in spec and (
        not math.isfinite(loud) or abs(loud - num(spec["lufs"], -70, 0)) > 1
    ):
        issues.append("loudness")
    start = float(meta["start_time"]) - float(video["start_time"])
    end = start + count / rate - float(video["duration"])
    if max(abs(start), abs(end)) * 1000 > tolerance_ms + 1e-5:
        issues.append("sync")
    if "pcm_sha256" in spec:
        if meta["codec_name"] != "pcm_s24le":
            issues.append("source_not_pcm24")
        if digest != checksum(spec["pcm_sha256"]):
            issues.append("pcm_sha256")
    return {
        "role": role,
        "file": output.name,
        "sha256": sha(output),
        "pcm24_sha256": digest,
        "source_codec": meta["codec_name"],
        "channels": meta["channels"],
        "rate": rate,
        "samples": count,
        "lufs": loud if math.isfinite(loud) else None,
        "dbtp": peak if math.isfinite(peak) else None,
        "offset_ms": round(start * 1000, 4),
        "tail_ms": round(end * 1000, 4),
        "issues": issues,
    }


def windows(track):
    # Compare 100 ms windows of the supplied post-fader stems, not the dry song.
    filt = (
        "aresample=48000,asetnsamples=n=4800:p=0,astats=metadata=1:reset=1:measure_perchannel=none:"
        "measure_overall=RMS_level,ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-"
    )
    log = execute(
        [
            *FF,
            "-protocol_whitelist",
            "file",
            "-f",
            "wav",
            "-i",
            str(track),
            "-af",
            filt,
            "-f",
            "null",
            "-",
        ]
    )
    return [float(v) for v in re.findall(rb"RMS_level=(\S+)", log.stdout)]


def inspect(movie, contract, output, reference=None):
    fields(contract, "video tracks tail_ms", "dialogue_margin_db")
    src = local_file(movie)
    pin = sha(src)
    video, tracks = streams(src)
    plans = rows(contract["tracks"], 0, 7)
    roles = [s["role"] for s in plans]
    check(
        len(set(roles)) == len(roles) and len(plans) == len(tracks),
        "轨道数量或角色不符",
    )
    tail = integer(contract["tail_ms"], 0, 500)
    with stage(output) as tmp:
        v = visual(src, video, contract["video"], tmp, reference)
        issues = v["issues"].copy()
        audio = []
        for i, (meta, plan) in enumerate(zip(tracks, plans, strict=True)):
            info = extract(src, i, meta, tmp, video, plan, tail)
            issues.extend(f"{info['role']}/{issue}" for issue in info["issues"])
            audio.append(info)
        masking = None
        if {"music", "dialogue"} <= set(roles):
            margin = num(contract["dialogue_margin_db"], 0, 36)
            speech = windows(tmp / "dialogue.wav")
            music = windows(tmp / "music.wav")
            active = 0
            flagged = []
            for i, s in enumerate(speech):
                if s >= -42:
                    active += 1
                    if i >= len(music) or s - music[i] < margin:
                        flagged.append(i * 100)
            if flagged or not active:
                issues.append("dialogue_margin")
            if any(
                abs(t["offset_ms"]) > 1
                for t in audio
                if t["role"] in {"music", "dialogue"}
            ):
                issues.append("stem_offset")
            masking = {"active_windows": active, "at_ms": flagged, "margin_db": margin}
        else:
            check("dialogue_margin_db" not in contract, "盖词检查需要两条分轨")
        check(sha(src) == pin, "检查期间母带发生变化")
        report = {
            "schema": "frametrace.local-master/1",
            "source_sha256": pin,
            "contract": contract,
            "video": v,
            "tracks": audio,
            "dialogue_risk": masking,
            "issues": issues,
            "state": "blocked" if issues else "review",
            "independent_acceptance": False,
            "listened": False,
        }
        from .pin_export import export_pins

        report["pin_files"] = export_pins(tmp, report)
        save(tmp / "review.json", report)
    return report
