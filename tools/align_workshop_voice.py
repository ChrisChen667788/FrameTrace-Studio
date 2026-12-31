"""Fit reviewed narration spans to the five-second beats of a directed workshop film."""

import argparse
import json
import math
import os
import subprocess
import tempfile
import wave
from pathlib import Path


def filters(spans, duration):
    """Use milliseconds from the original recording, before any stretch or padding."""
    if type(spans) is not list or not 1 <= len(spans) <= 64:
        raise ValueError("需要一至六十四条起止时间")
    graph = []
    packets = []
    end = 0
    for i, span in enumerate(spans):
        if (
            not isinstance(span, list)
            or len(span) != 2
            or not all(type(t) is int for t in span)
        ):
            raise ValueError("时间必须是整数毫秒")
        a, b = span
        if not end <= a < b <= duration or b - a < 200 or b - a > 5200:
            raise ValueError(f"第 {i + 1} 条过长、过短、越界或重叠，请复核切点")
        end = b
        speed = max(1, (b - a) / 4760)
        # At most 9.25% faster. Silence fills the remainder of each fixed-length beat.
        graph.append(
            f"[1:a:0]atrim=start_sample={a * 48}:end_sample={b * 48},"
            f"asetpts=PTS-STARTPTS,atempo={speed:.8f},"
            f"adelay=100:all=1,apad=whole_len=240000,atrim=end_sample=240000,asetpts=N/SR/TB[a{i}]"
        )
        packets.append(f"[a{i}]")
    graph.append(
        "".join(packets) + f"concat=n={len(spans)}:v=0:a=1,asetpts=N/SR/TB[narration]"
    )
    return ";".join(graph)


def streams(path):
    raw = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-f",
            "mov",
            "-protocol_whitelist",
            "file",
            "-show_entries",
            "stream=codec_type,nb_frames,avg_frame_rate,duration,sample_rate,channels",
            "-of",
            "json",
            str(path.absolute()),
        ],
        timeout=30,
    )
    return json.loads(raw)["streams"]


def mix(video, recording, spans, out):
    if out.suffix.lower() != ".mp4" or os.path.lexists(out):
        raise ValueError("使用新的 MP4 文件名")
    if not video.is_file() or not recording.is_file():
        raise ValueError("需要本机视频和录音")
    with wave.open(str(recording), "rb") as wav:
        if (wav.getsampwidth(), wav.getframerate(), wav.getnchannels()) != (
            2,
            48000,
            2,
        ):
            raise ValueError("需要双声道 48 kHz PCM16 WAV")
        graph = filters(spans, wav.getnframes() // 48)
    before = streams(video)
    count = len(spans)
    if (
        len(before) != 1
        or before[0]["codec_type"] != "video"
        or before[0]["avg_frame_rate"] != "24/1"
        or int(before[0]["nb_frames"]) != count * 120
    ):
        raise ValueError("需要无声的工坊样片，且每五秒一条旁白")
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        dest = Path(temp).resolve() / "narrated.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-n",
                "-v",
                "error",
                "-xerror",
                "-f",
                "mov",
                "-protocol_whitelist",
                "file",
                "-i",
                str(video.absolute()),
                "-f",
                "wav",
                "-protocol_whitelist",
                "file",
                "-i",
                str(recording.absolute()),
                "-filter_complex",
                graph,
                "-map",
                "0:v:0",
                "-map",
                "[narration]",
                "-map_metadata",
                "-1",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                str(dest),
            ],
            check=True,
            timeout=300,
        )
        v, a = streams(dest)
        if (
            v != before[0]
            or a["codec_type"] != "audio"
            or a["sample_rate"] != "48000"
            or a["channels"] != 2
            or not math.isclose(float(a["duration"]), 5 * count, abs_tol=0.022)
        ):
            raise ValueError("合成时长或轨道检查失败")
        os.link(dest, out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ["video", "recording", "spans", "output"]:
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    if not args.spans.is_file() or args.spans.stat().st_size > 16384:
        raise SystemExit("切点文件不正确")
    mix(
        args.video,
        args.recording,
        json.loads(args.spans.read_text(encoding="utf-8")),
        args.output,
    )


if __name__ == "__main__":
    main()
