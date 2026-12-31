"""Deterministic tests for #68. The renderer and ground truth do not import the detector."""

import argparse
import hashlib
import json
import random
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

SIZE = (320, 180)
COUNT = 72
FPS = 24
CUT = 36
CASES = ("clean", "slow", "holds", "occluded", "vfr", "pq")


def truth():
    # Explicit zero-based labels, independent of the rendering and detection code.
    return {
        "schema": "frametrace.synthetic-picture/1",
        "frames_per_clip": 72,
        "frame_labels": {
            "clean": {},
            "slow": {},
            "holds": {
                "freeze": [8, 9],
                "near_freeze": [17, 18, 19, 20, 21, 69, 70, 71],
                "black": [58, 59, 60, 61],
            },
            "occluded": {"occlusion": [23, 46, 47, 48, 71]},
            "vfr": {},
            "pq": {},
        },
        "stream_issues": {"vfr": ["fps", "pts@1"], "pq": ["hdr"]},
        "controls": {
            "clean": "F36 duplicates F35 at a declared shot boundary",
            "slow": "one pixel per frame, F36 declared cut",
            "holds": "F34-37 split across F36; two short holds, no freeze alarm",
            "occluded": "F67 alteration outside protected box",
            "vfr": "one 1/24 s gap inserted before F25",
            "pq": "synthetic 10-bit BT.2020/PQ signaling only, no color assessment",
        },
    }


def write(path, value):
    with path.open("x", encoding="utf8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def position(i, slow=False):
    phase = i if i < CUT else COUNT - i - 1
    return 20 + phase * (1 if slow else 6)


def plate(i, slow=False):
    # A trolley carries a high-contrast marker. Only the trolley moves.
    x = position(i, slow)
    image = Image.new("RGB", SIZE, "#122535")
    d = ImageDraw.Draw(image)
    for k in range(0, 320, 16):
        d.line((k, 30, k, 154), fill="#1b394a")
        d.line((k, 139, k, 144 if k % 64 else 149), fill="#75a4aa")
    for y in range(30, 156, 16):
        d.line((0, y, 319, y), fill="#1b394a")
    d.text((12, 8), "FT  /  68     TRACK TEST", fill="#a7d8da")
    d.text((226, 8), "SYNTHETIC", fill="#ffb24c")
    d.rectangle((0, 125, 319, 131), fill="#558293")
    d.rectangle((0, 129, 319, 130), fill="#9bbdc2")
    for j in (x + 9, x + 47):
        d.ellipse((j - 6, 112, j + 6, 124), fill="#92bac5")
        d.ellipse((j - 3, 115, j + 3, 121), fill="#162939")
    d.rounded_rectangle((x, 64, x + 55, 111), 5, fill="#edaa36", outline="#fbe1ae")
    d.ellipse((x + 10, 70, x + 45, 105), fill="#0a3843", outline="#faecb4", width=2)
    d.ellipse((x + 18, 78, x + 37, 97), fill="#37d1bf")
    d.line((x + 28, 74, x + 28, 101), fill="#ffffff", width=2)
    d.line((x + 14, 88, x + 41, 88), fill="#ffffff", width=2)
    return image


def noise(anchor, seed):
    values = random.Random(seed).randbytes(SIZE[0] * SIZE[1])
    plane = Image.frombytes("L", SIZE, values).point(lambda p: 127 if p < 128 else 129)
    return ImageChops.add(anchor, Image.merge("RGB", [plane] * 3), offset=-128)


def render(case, i):
    if case == "holds":
        if 8 <= i < 10:
            return plate(7)
        if 17 <= i < 22:
            return noise(plate(16), i)
        if 35 <= i < 38:
            return noise(plate(34), 35 if i == 36 else i)
        if 58 <= i < 62:
            return Image.new("RGB", SIZE, ((0, 5, 1, 5)[i - 58],) * 3)
        if i >= 69:
            return noise(plate(68), i)
    im = plate(i, case == "slow")
    if case == "occluded":
        x = position(i)
        if i == 23:
            im.paste("#ee3844", (x + 23, 82, x + 33, 94))
        if 46 <= i < 49:
            im.paste("#d83951", (x, 64, x + 42, 112))
        if i == 67:
            im.paste("#d83951", (x + 56, 64, x + 84, 112))
        if i == 71:
            im.putpixel((x + 55, 111), (255, 0, 0))
    return im


def encode(case, path):
    opts = ["-c:v", "libx264rgb", "-crf", "0"]
    if case == "vfr":
        opts += ["-vf", r"setpts=PTS+gte(N\,25)"]
    elif case == "pq":
        opts = [
            "-c:v",
            "libx264",
            "-crf",
            "12",
            "-pix_fmt",
            "yuv420p10le",
            "-x264-params",
            "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
            "-movflags",
            "+write_colr",
        ]
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-xerror",
            "-f",
            "rawvideo",
            "-s",
            "320x180",
            "-pix_fmt",
            "rgb24",
            "-r",
            str(FPS),
            "-i",
            "pipe:0",
            *opts,
            "-threads",
            "1",
            "-fps_mode",
            "passthrough",
            "-video_track_timescale",
            "24000",
            str(path),
        ],
        input=b"".join(render(case, i).tobytes() for i in range(COUNT)),
        check=True,
        timeout=40,
    )
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,pix_fmt,color_transfer,color_primaries,color_space,time_base,avg_frame_rate,nb_frames:packet=pts",
            "-of",
            "json",
            str(path),
        ],
        timeout=15,
    )
    result = json.loads(probe)
    stream = result["streams"][0]
    pts = sorted(p["pts"] for p in result["packets"])
    expected = [1000 * (i + int(case == "vfr" and i >= 25)) for i in range(COUNT)]
    if pts != expected or stream["time_base"] != "1/24000":
        raise ValueError(f"Unexpected packet timing in {case}")
    if case == "pq" and (
        stream["pix_fmt"] != "yuv420p10le"
        or stream.get("color_transfer") != "smpte2084"
        or stream.get("color_primaries") != "bt2020"
        or stream.get("color_space") != "bt2020nc"
    ):
        raise ValueError("Missing 10-bit PQ signaling")
    return result


def contract(case, reference):
    spec = {
        "width": SIZE[0],
        "height": SIZE[1],
        "codec": "h264",
        "fps": str(FPS),
        "frames": COUNT,
        "cuts": [0, CUT],
        "motion": True,
        "near_freeze": {"min_frames": 4, "tolerance": 2},
        "events": [
            {"id": "pass", "start": 15, "end": 25},
            {"id": "turn", "start": 34, "end": 38},
            {"id": "return", "start": 46, "end": 49},
            {"id": "park", "start": 68, "end": 72},
        ],
    }
    if case == "occluded":
        spec.update(
            protect_track=[
                {"frame": 0, "box": [20, 64, 76, 112]},
                {"frame": 35, "box": [230, 64, 286, 112]},
                {"frame": 36, "box": [230, 64, 286, 112]},
                {"frame": 71, "box": [20, 64, 76, 112]},
            ],
            reference_sha256=digest(reference),
            tolerance=0,
        )
    return {"video": spec, "tracks": [], "tail_ms": 0}


def build(root):
    root.mkdir()
    write(root / "truth.json", truth())
    for case in CASES:
        probe = encode(case, root / f"{case}.mov")
        write(root / f"{case}.probe.json", probe)
        write(root / f"{case}.json", contract(case, root / "clean.mov"))
    write(root / "manifest.json", {p.name: digest(p) for p in sorted(root.iterdir())})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Create #68 test movies in a new folder"
    )
    parser.add_argument("output", type=Path)
    build(parser.parse_args().output)
