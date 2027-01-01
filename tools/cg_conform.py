"""Conform the 60-second internal mill review. A Metal preview cannot close a Cycles job."""

import argparse
import json
import uuid
import wave
from pathlib import Path

from frametrace.cg_render import (
    RESERVE,
    call,
    digest,
    exclusive,
    guard,
    inspect_video,
    read,
    receipt,
    run_child,
    write,
)
from frametrace.cg_sound import check_edit, loudness, manifest
from frametrace.fusion import CUTS, sha
from frametrace.storage_profile import storage_root
from tools.fusion_titles import produce, subtitles


def facts(project):
    physics = project / "physics/input.json"
    src = read(physics)
    ref = read(project / "review/references.json")
    qc = read(project / "review/fusion-qc.json")
    m = src["stats"]
    if (
        ref["input"] != sha(physics)
        or [ref["broken"], ref["fragments"]] != [m["broken"], m["fragments"]]
        or m["broken"] != len(src["events"])
        or m["broken"] + m["remaining"] != 72
        or src["schema"] != "frametrace.cg-fluid.v1"
    ):
        raise ValueError("算例或标题与源事件不一致")
    if (
        qc["status"] != "clear"
        or not qc["passed"]
        or qc["issues"]
        or list(qc["cuts"]) != list(CUTS)
        or qc["summary"]["depth_frames"] != 1440
        or qc["summary"]["frames"] != 1440
    ):
        raise ValueError("遮挡、轨迹或镜头检测未完成")
    return [m["broken"], m["fragments"]]


def cycles_movie(project, folder):
    plan = read(folder / "plan.json")
    state = read(folder / "status.json")
    movie = folder / "assembly.mp4"
    if (
        plan["job"] != digest({k: v for k, v in plan.items() if k != "job"})
        or plan["blend"] != sha(project / "work/湿磨装配-材质细化.blend")
        or plan["physics"] != sha(project / "physics/input.json")
        or plan["map"] != sha(project / "work/preview/frames.json")
        or state["job"] != plan["job"]
        or state["state"] != "assembled"
        or state["verified"] != 1440
        or plan["width"] != 3840
        or state["film"]["sha256"] != sha(movie)
    ):
        raise ValueError("精渲工程或全片回执不匹配")
    span = []
    for a, b in plan["ranges"]:
        if not receipt(folder, plan, list(range(a, b + 1))):
            raise ValueError("未找到分段回执")
        span.extend(range(a, b + 1))
    if span != list(range(1, 1441)):
        raise ValueError("未完成全部镜头")
    inspect_video(movie, 3840, 1440, "yuv444p10le")
    return movie


def check_sound(movie):
    streams = json.loads(
        call(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,sample_rate,channels,duration,start_time",
                "-of",
                "json",
                str(movie),
            ]
        )
    )["streams"]
    if (
        len(streams) != 2
        or [s["codec_type"] for s in streams] != ["video", "audio"]
        or any(
            abs(float(s["duration"]) - 60) > 0.005
            or abs(float(s["start_time"])) > 0.001
            for s in streams
        )
        or streams[1]["sample_rate"] != "48000"
        or streams[1]["channels"] != 2
    ):
        raise ValueError("混音未对齐")
    return streams[1]


def _mix(project, audio, target, cycles):
    base = storage_root()
    if base and not target.resolve().is_relative_to(base):
        raise ValueError("成片须写到已配置的工作盘")
    tmp = target.with_suffix("." + uuid.uuid4().hex + ".partial.mp4")
    meta = target.with_suffix(".json")
    if target.suffix != ".mp4" or any(x.is_symlink() for x in (target, tmp, meta)):
        raise ValueError("需要新的 mp4 文件名")
    guard(target.parent, RESERVE + 600 * 1024**2, target.parent.stat().st_dev)
    stats = facts(project)
    edit = read(audio / "edit.json")
    srt = audio / "narration.srt"
    cues = check_edit(edit, srt.read_text(), project / "physics/input.json")
    loudness(edit["meter"])
    if subtitles(srt) != cues:
        raise ValueError("字幕帧与配音轨不符")
    with wave.open(str(audio / "mix.wav")) as f:
        if (f.getnframes(), f.getframerate(), f.getnchannels()) != (2880000, 48000, 2):
            raise ValueError("混音时基错误")
    titles = project / "titles"
    if not titles.exists():
        produce(srt, titles, stats)
    track = read(titles / "timing.json")
    if (
        track["physics"] != stats
        or track["cues"] != [list(c) for c in cues]
        or track["frames"] != 1440
    ):
        raise ValueError("请隔离过期标题并重新生成")
    title = titles / "titles.mov"
    movie = cycles_movie(project, cycles) if cycles else project / "review/preview.mp4"
    sources = {
        "source": sha(movie),
        "physics": sha(project / "physics/input.json"),
        "title": sha(title),
        "sound": manifest(audio, edit["stems"]),
    }
    link = titles / "sources.json"
    locked = {k: sources[k] for k in ("title", "physics", "sound")}
    if link.exists() and read(link) != locked:
        raise ValueError("标题或混音已变更，请重新套底核对")
    if not link.exists():
        write(link, locked)
    grade = (
        "format=yuv420p"
        if cycles
        else "eq=contrast=1.028:brightness=0.004:saturation=0.96,format=yuv420p"
    )
    renderer = "cycles" if cycles else "metal"
    if meta.exists() or target.exists():
        return recover(target, meta, sources, renderer)
    run_child(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-filter_complex_threads",
            "3",
            "-i",
            str(movie),
            "-i",
            str(title),
            "-i",
            str(audio / "mix.wav"),
            "-filter_complex",
            f"[0:v]{grade}[base];[base][1:v]overlay=alpha=straight:format=yuv420:repeatlast=1,format=yuv420p[video]",
            "-map",
            "[video]",
            "-map",
            "2:a:0",
            "-fps_mode",
            "passthrough",
            "-c:v",
            "h264_videotoolbox",
            "-b:v",
            "46M",
            "-maxrate",
            "60M",
            "-g",
            "48",
            "-colorspace",
            "bt709",
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-c:a",
            "aac",
            "-b:a",
            "224k",
            "-movflags",
            "+faststart",
            str(tmp),
        ],
        check=True,
    )
    doc = {
        **sources,
        "video": inspect_video(tmp, 3840, 1440, "yuv420p"),
        "audio": check_sound(tmp),
        "renderer": "cycles" if cycles else "metal",
        "sha256": sha(tmp),
        "calibrated": False,
        "signed_off": False,
    }
    # Only recover the exact staging identity after an interrupted rename.
    write(meta, {**doc, "staging": tmp.name})
    tmp.rename(target)
    write(meta, doc)
    return doc


def recover(target, meta, sources, renderer):
    import re

    if not meta.is_file():
        raise ValueError("没有合成回执，保留原文件")
    record = read(meta)
    if (
        any(record.get(k) != v for k, v in sources.items())
        or record.get("renderer") != renderer
        or record.get("signed_off") is not False
    ):
        raise ValueError("原文件来源或用途不同")
    stage = record.get("staging")
    if not target.exists():
        if not isinstance(stage, str) or not re.fullmatch(
            re.escape(target.stem) + r"\.[0-9a-f]{32}\.partial\.mp4", stage
        ):
            raise ValueError("没有可信的暂存片名")
        tmp = target.with_name(stage)
        if tmp.is_symlink() or sha(tmp) != record["sha256"]:
            raise ValueError("暂存文件已变化")
        tmp.rename(target)
    if target.is_symlink() or sha(target) != record["sha256"]:
        raise ValueError("原文件已经变化")
    if stage:
        del record["staging"]
        write(meta, record)
    return record


def mix(project, audio, target, cycles=None):
    base = storage_root()
    if base and not target.resolve().is_relative_to(base):
        raise ValueError("成片须写到已配置的工作盘")
    with exclusive(target.parent):
        if cycles:
            with exclusive(cycles):
                return _mix(project, audio, target, cycles)
        return _mix(project, audio, target, None)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("project", "audio", "target"):
        p.add_argument(k, type=Path)
    p.add_argument("--cycles", type=Path)
    opt = p.parse_args()
    print(json.dumps(mix(opt.project, opt.audio, opt.target, opt.cycles)))
