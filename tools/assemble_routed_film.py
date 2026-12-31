"""Join reviewed 24 fps cuts locally, with an exact 48 kHz stereo sample grid.

Usage: python -m tools.assemble_routed_film cuts.json new.mp4
The manifest supplies data only. FFmpeg sees only private, hash-checked snapshots.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import stat
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path

FPS = 24
RATE = 48000
SAMPLES = RATE // FPS
MAX_FRAMES = 30 * 60 * FPS
MAX_BYTES = 4 * 1024**3
FF = ("ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n")
LOCAL = ("-protocol_whitelist", "file")
MOV = (*LOCAL, "-f", "mov", "-enable_drefs", "0", "-use_absolute_path", "0")
READ = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(fd):
    info = os.fstat(fd)
    require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "必须为普通文件，禁止链接"
    )
    return info.st_size


def unique(pairs):
    obj = dict(pairs)
    require(len(pairs) == len(obj), "清单有重复字段")
    return obj


def manifest(path: Path):
    require(path.suffix == ".json", "需要本地 JSON 镜头清单")
    with os.fdopen(os.open(path, READ), "rb") as src:
        require(regular(src.fileno()) <= 1048576, "清单超过 1 MiB")
        data = json.loads(src.read(1048577), object_pairs_hook=unique)
    require(
        isinstance(data, dict)
        and data.get("schema") == "frametrace.cuts.v1"
        and data.get("fps") == FPS,
        "清单必须使用 frametrace.cuts.v1 和 24 fps",
    )
    shots = data.get("shots")
    require(isinstance(shots, list) and 1 <= len(shots) <= 128, "镜头数量范围为 1–128")
    ids = set()
    for row in shots:
        require(isinstance(row, dict), "镜头记录必须为对象")
        name = row.get("id")
        require(
            isinstance(name, str)
            and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name)
            and name not in ids,
            "镜头 ID 缺失、无效或重复",
        )
        ids.add(name)
        require(
            type(row.get("frames")) is int and row["frames"] > 0,
            f"{name} 帧数必须为正整数",
        )
        require(
            row.get("audio") in ("source", "silent"),
            f"{name} 音轨应为 source 或 silent",
        )
        digest = row.get("sha256")
        require(
            isinstance(digest, str) and re.fullmatch(r"[0-9a-fA-F]{64}", digest),
            f"{name} 缺少 SHA-256",
        )
        media = row.get("media")
        require(
            isinstance(media, str)
            and media.lower().endswith(".mp4")
            and not re.search(r"[:\\\x00-\x1f]", media)
            and all(p not in ("", ".", "..") for p in media.split("/")),
            f"{name} 仅支持清单目录内的相对 MP4 路径",
        )
    require(sum(s["frames"] for s in shots) <= MAX_FRAMES, "总时长不能超过 30 分钟")
    return shots


def snapshot(root, row, target, remaining):
    """Walk with no-follow descriptors and hash the same bytes the decoder reads."""
    parts = row["media"].split("/")
    name = row["id"]
    directory = os.dup(root)
    try:
        for part in parts[:-1]:
            child = os.open(part, READ | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(parts[-1], READ, dir_fd=directory)
    except OSError as exc:
        raise ValueError(f"{name} 无法打开本地镜头，检查路径与符号链接") from exc
    finally:
        os.close(directory)
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as src, target.open("xb") as dst:
        size = regular(src.fileno())
        require(0 < size <= remaining, f"{name} 文件为空或总素材超过 4 GiB")
        copied = 0
        while chunk := src.read(1048576):
            copied += len(chunk)
            require(copied <= size, f"{name} 复制期间文件有变动")
            digest.update(chunk)
            dst.write(chunk)
        require(
            copied == size
            and hmac.compare_digest(digest.hexdigest(), row["sha256"].lower()),
            f"{name} SHA-256 与清单不符",
        )
    return remaining - size


def run(args, reason, stdout=subprocess.PIPE):
    result = subprocess.run(
        args,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=subprocess.PIPE,
        timeout=900,
        check=False,
    )
    require(result.returncode == 0 and not result.stderr, reason)
    return result.stdout


def probe(path, name, expected, audio, final=False):
    blob = run(
        [
            "ffprobe",
            "-v",
            "error",
            *MOV,
            "-show_frames",
            "-show_streams",
            "-show_entries",
            "stream=codec_type,codec_name,start_pts,time_base,width,height,pix_fmt,avg_frame_rate,sample_rate,channels,duration_ts,profile,level,has_b_frames,color_space,color_range,color_transfer,color_primaries:stream_side_data=rotation:frame=media_type,pts,key_frame,nb_samples",
            "-of",
            "json",
            path,
        ],
        f"{name} 无法完整解码 MP4",
    )
    data = json.loads(blob)
    streams = data.get("streams", [])
    videos = [s for s in streams if s["codec_type"] == "video"]
    sounds = [s for s in streams if s["codec_type"] == "audio"]
    require(
        len(videos) == 1
        and len(streams) == 1 + len(sounds)
        and len(sounds) == int(audio),
        f"{name} 音轨声明与实际流不符，或含额外轨道",
    )
    v = videos[0]
    require(
        v["codec_name"] == "h264"
        and (v["width"], v["height"]) == (1280, 720)
        and not any(sd.get("rotation") for sd in v.get("side_data_list", [])),
        f"{name} 需要 1280×720 横向 H.264",
    )
    require(
        v.get("color_transfer") not in ("smpte2084", "arib-std-b67")
        and v.get("color_primaries") != "bt2020",
        f"{name} 请先将 HDR 或广色域素材转换为 SDR",
    )
    frames = [f for f in data.get("frames", []) if f.get("media_type") == "video"]
    require(
        len(frames) == expected, f"{name} 实际 {len(frames)} 帧，清单 {expected} 帧"
    )
    unit = Fraction(v["time_base"])
    require(
        frames[0]["key_frame"] == 1
        and all("pts" in f and f["pts"] * unit * FPS == i for i, f in enumerate(frames))
        and v.get("duration_ts", 0) * unit * FPS == expected,
        f"{name} 时基错误，要求从零开始的恒定 24 fps",
    )
    if audio:
        a = sounds[0]
        require(
            a["codec_name"] == "aac"
            and a.get("sample_rate") == str(RATE)
            and a.get("channels") in (1, 2)
            and any(f.get("media_type") == "audio" for f in data.get("frames", [])),
            f"{name} 需要 48 kHz 单声道或立体声 AAC",
        )
        audio_unit = Fraction(a["time_base"]) * RATE
        duration = a.get("duration_ts", 0) * audio_unit
        require(
            a.get("start_pts") == 0 and abs(duration - expected * SAMPLES) < SAMPLES,
            f"{name} 源音轨起点不为零或与画面相差至少一帧",
        )
        decoded = 0
        for f in data["frames"]:
            if f.get("media_type") != "audio":
                continue
            require(
                f.get("pts", -1) * audio_unit == decoded and f.get("nb_samples", 0) > 0,
                f"{name} 音轨时间戳不连续",
            )
            decoded += f["nb_samples"]
        require(abs(decoded - duration) < 1024, f"{name} 解码采样数与音轨时长不符")
        if final:
            require(
                a.get("start_pts") == 0
                and a.get("channels") == 2
                and a.get("duration_ts", 0) * Fraction(a["time_base"]) * RATE
                == expected * SAMPLES,
                "成片音轨长度或起点不符合帧时基",
            )
    return {
        k: v.get(k)
        for k in (
            "pix_fmt",
            "profile",
            "level",
            "has_b_frames",
            "color_space",
            "color_range",
            "color_transfer",
            "color_primaries",
        )
    }


def prepare(tmp, directory, shots):
    remaining = MAX_BYTES
    formats = set()
    cuts = []
    total = 0
    pcm = tmp / "audio.pcm"
    with pcm.open("xb", buffering=0) as sound:
        for i, row in enumerate(shots):
            source = tmp / f"clip{i}.mp4"
            video = tmp / f"track{i}.mp4"
            name = row["id"]
            count = row["frames"]
            remaining = snapshot(directory, row, source, remaining)
            voice = row["audio"] == "source"
            fmt = probe(source, name, count, voice)
            formats.add(frozenset(fmt.items()))
            # The concat demuxer can leak the first stream's BT.709 matrix
            # into a later untagged clip. Make swscale's SDR default explicit.
            tag = []
            if fmt["color_space"] in (None, "unknown", "unspecified"):
                tag = ["-bsf:v", "h264_metadata=matrix_coefficients=6"]
            # Strip audio before concat. A padded AAC packet must not shift the next cut.
            run(
                [
                    *FF,
                    *MOV,
                    "-i",
                    source,
                    "-map",
                    "0:v:0",
                    "-map_metadata",
                    "-1",
                    "-map_chapters",
                    "-1",
                    "-c:v",
                    "copy",
                    *tag,
                    "-video_track_timescale",
                    "24000",
                    "-movie_timescale",
                    "48000",
                    video,
                ],
                f"{name} 视频分离失败",
            )
            cuts.append("file " + video.name)
            samples = count * SAMPLES
            if voice:
                run(
                    [
                        *FF,
                        *MOV,
                        "-i",
                        source,
                        "-map",
                        "0:a:0",
                        "-af",
                        f"aresample={RATE}:first_pts=0,apad=whole_len={samples},atrim=end_sample={samples}",
                        "-ac",
                        "2",
                        "-ar",
                        str(RATE),
                        "-f",
                        "s16le",
                        "pipe:1",
                    ],
                    f"{name} 音频解码失败",
                    stdout=sound,
                )
            else:
                sound.seek(samples * 4, os.SEEK_CUR)
                sound.truncate()
            total += count
            require(sound.tell() == total * SAMPLES * 4, f"{name} PCM 采样数不符")
            source.unlink()
    (tmp / "list.txt").write_text("\n".join(cuts) + "\n", encoding="ascii")
    return len(formats) == 1, total


def mux(tmp, total, copy):
    target = tmp / ("copy.mp4" if copy else "encode.mp4")
    codec = (
        ["-c:v", "copy"]
        if copy
        else [
            "-c:v",
            "libx264",
            "-threads",
            "3",
            "-crf",
            "15",
            "-pix_fmt",
            "yuv420p",
            "-vf",
            # Preserve concat timestamps. Counting frames with setpts=N
            # restarts at zero when input color tags reset the filter graph.
            # Decode each SDR input with its own color matrix before
            # writing one video track. Untagged YUV uses swscale's default.
            "settb=1/24,format=rgb24,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-colorspace:v",
            "bt709",
            "-color_range:v",
            "tv",
            "-fps_mode:v",
            "passthrough",
            "-enc_time_base:v",
            "1:24",
        ]
    )
    run(
        [
            *FF,
            *LOCAL,
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            tmp / "list.txt",
            *LOCAL,
            "-f",
            "s16le",
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-i",
            tmp / "audio.pcm",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-map_metadata",
            "-1",
            "-map_chapters",
            "-1",
            *codec,
            "-video_track_timescale",
            "24000",
            "-movie_timescale",
            "48000",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            target,
        ],
        "本机 FFmpeg 拼接失败，请检查编码参数",
    )
    probe(target, "成片", total, True, final=True)
    return target


def assemble(plan: Path, output: Path):
    require(
        output.suffix == ".mp4" and not os.path.lexists(output),
        "目标必须是尚不存在的 MP4 文件",
    )
    shots = manifest(plan)
    with tempfile.TemporaryDirectory(
        dir=output.absolute().parent, prefix=".ft-cuts-"
    ) as folder:
        tmp = Path(folder)
        root = os.open(plan.absolute().parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            copy, total = prepare(tmp, root, shots)
        finally:
            os.close(root)
        try:
            target = mux(tmp, total, copy)
        except ValueError:
            if not copy:
                raise
            copy = False
            target = mux(tmp, total, False)
        with target.open("rb") as src:
            digest = hashlib.file_digest(src, "sha256").hexdigest()
        os.link(target, output)
    return {
        "shots": len(shots),
        "frames": total,
        "fps": FPS,
        "seconds": total / FPS,
        "video": "copy" if copy else "libx264",
        "audio": "AAC 48000 stereo",
        "samples": total * SAMPLES,
        "source_shots": sum(s["audio"] == "source" for s in shots),
        "sha256": digest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cuts", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(assemble(args.cuts, args.output), ensure_ascii=False))
    except (
        ValueError,
        OSError,
        subprocess.TimeoutExpired,
        ZeroDivisionError,
        KeyError,
        RecursionError,
    ) as exc:
        parser.exit(2, f"合成失败 · {exc}\n")


if __name__ == "__main__":
    main()
