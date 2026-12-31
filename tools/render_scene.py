"""Build an editable Blender scene from a checked studio plan, without network access."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

from frametrace.production_workshop.plant_cad import features
from frametrace.scene_direction import BRIEFS, SCHEMA, make_prompt, parse
from frametrace.scene_metrics import measure, motion
from frametrace.scene_visibility import sightlines, visibility_track
from tools.direct_scene import save

WORKER = Path(__file__).resolve().with_name("blender_scene_worker.py")


def digest(file):
    with file.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _read(folder, name, limit=65536):
    f = folder / name
    if f.is_symlink() or not f.is_file() or f.stat().st_size > limit:
        raise ValueError(f"无效的 {name}")
    return f.read_bytes()


def checked(source):
    run = json.loads(_read(source, "run.json"))
    if (
        not isinstance(run, dict)
        or run.get("schema") != SCHEMA
        or run.get("validated") is not True
        or type(run.get("step")) is not int
        or run["step"] not in BRIEFS
    ):
        raise ValueError("需要通过检查的内置工件导演稿")
    task = next(t for t in features() if t.step == run["step"])
    raw = _read(source, "direction.json", 16384)
    parse(raw.decode("utf-8"))
    prompt = _read(source, "prompt.txt")
    if (
        hashlib.sha256(raw).hexdigest() != run.get("direction_sha256")
        or hashlib.sha256(prompt).hexdigest() != run.get("prompt_sha256")
        or (
            not run.get("refined")
            and prompt != make_prompt(task.step, task.example).encode()
        )
    ):
        raise ValueError("导演稿或题目发生变化，请重新校验")
    return task, raw


def subject_mask(root, key):
    # Rasterise only the projected CAD triangles. This preserves internal
    # openings and excludes the floor, which is always below the solid.
    with Image.open(root / f"{key}.png") as im:
        width, height = im.size
    proj = json.loads(_read(root, key + ".projection.json", 8 * 1024**2))
    pixels = [
        (round(x * width - 0.5), round(y * height - 0.5)) for x, y in proj["vertices"]
    ]
    mask = Image.new("L", (width, height))
    pen = ImageDraw.Draw(mask)
    for tri in proj["faces"]:
        pen.polygon([pixels[k] for k in tri], fill=255)
    dest = root / f"{key}.mask.png"
    mask.save(dest)
    return dest


def encode(root):
    dest = root / "film.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-xerror",
            "-framerate",
            "24",
            "-start_number",
            "1",
            "-i",
            root / "frames" / "%04d.png",
            "-vf",
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-colorspace",
            "bt709",
            "-color_range",
            "tv",
            "-c:v",
            "libx264",
            "-crf",
            "15",
            "-threads",
            "3",
            "-an",
            "-map_metadata",
            "-1",
            "-movflags",
            "+faststart",
            dest,
        ],
        check=True,
        timeout=600,
    )
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=width,height,codec_type,duration,time_base:frame=pts",
                "-of",
                "json",
                dest,
            ],
            timeout=120,
        )
    )
    (stream,) = info["streams"]
    a, b = map(int, stream["time_base"].split("/"))
    if (
        stream["codec_type"] != "video"
        or float(stream["duration"]) != 3
        or len(info["frames"]) != 72
        or any(row["pts"] * 24 * a != i * b for i, row in enumerate(info["frames"]))
    ):
        raise ValueError("运镜未通过逐帧检查")
    return {
        "frames": 72,
        "fps": 24,
        "width": stream["width"],
        "height": stream["height"],
        "sha256": digest(dest),
    }


def assess(root):
    info = json.loads(_read(root, "scene.json", 2**20))
    settings = json.loads(_read(root, "settings.json"))
    step = settings["step"]
    path = info["motion"]
    if len(path) != 72 or [s["frame"] for s in path] != list(range(1, 73)):
        raise ValueError("相机时间线不完整")
    dims = json.loads(_read(root, "parameters.json"))
    metrics = {
        "step": step,
        "settings": settings,
        "geometry": info["size_mm"],
        "hashes": {
            k: digest(root / k)
            for k in ["part.step", "part.glb", "scene.blend", "direction.json"]
        },
        "motion": motion(
            [[s["azimuth"], s["elevation"], s["lens"], s["fill"]] for s in path]
        ),
        "visibility": visibility_track(step, dims, path, settings["width"]),
        "stills": {},
    }
    for i, key in [(0, "start"), (36, "hero"), (71, "end")]:
        image = root / f"{key}.png"
        snapshot = measure(image, subject_mask(root, key))
        if (snapshot["width"], snapshot["height"]) != (
            settings["width"],
            settings["width"] * 9 // 16,
        ):
            raise ValueError("关键帧分辨率不符")
        metrics["stills"][key] = {
            **snapshot,
            **sightlines(step, dims, path[i], snapshot["width"]),
            "sha256": digest(image),
        }
    if settings["motion"]:
        metrics["video"] = encode(root)
    save(root / "quality.json", metrics)
    return metrics


def build(
    source,
    output,
    *,
    width=1920,
    samples=32,
    device="CPU",
    film_width=1280,
    film_samples=6,
    animate=False,
):
    task, raw = checked(source)
    if (
        device not in ("CPU", "METAL", "CUDA", "OPTIX", "HIP")
        or width not in (640, 960, 1280, 1920, 2560, 3840)
        or film_width not in (640, 960, 1280, 1920)
        or not 1 <= samples <= 256
        or not 1 <= film_samples <= 64
    ):
        raise ValueError("无效的渲染参数")
    blender = shutil.which("blender")
    if not blender or (
        animate and not all(shutil.which(k) for k in ["ffmpeg", "ffprobe"])
    ):
        raise ValueError("请将 Blender 和需要的 FFmpeg、ffprobe 加入 PATH")
    output = output.absolute()
    output.mkdir(mode=0o700)
    # Rebuild trusted geometry locally on every run. No third-party script,
    # URL or mesh location travels through the director response.
    result = task.run(task.example)
    for name, data in result.files.items():
        (output / name).write_bytes(data)
    (output / "direction.json").write_bytes(raw)
    save(
        output / "settings.json",
        {
            "step": task.step,
            "width": width,
            "samples": samples,
            "device": device,
            "motion": animate,
            "film_width": film_width,
            "film_samples": film_samples,
        },
    )
    with (output / "blender.log").open("xb") as log:
        subprocess.run(
            [
                blender,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                WORKER,
                "--",
                output,
            ],
            check=True,
            timeout=3600,
            stdout=log,
            stderr=subprocess.STDOUT,
            env={
                k: v
                for k, v in os.environ.items()
                if k
                in {
                    "HOME",
                    "USER",
                    "PATH",
                    "TMPDIR",
                    "LANG",
                    "LC_ALL",
                    "DISPLAY",
                    "XDG_RUNTIME_DIR",
                    "SYSTEMROOT",
                }
            },
        )
    return assess(output)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--samples", type=int, default=32)
    p.add_argument("--device", default="CPU")
    p.add_argument("--motion", action="store_true", dest="animate")
    p.add_argument("--film-width", type=int, default=1280)
    p.add_argument("--film-samples", type=int, default=6)
    try:
        data = build(**vars(p.parse_args()))
        print(json.dumps(data["stills"]["hero"], ensure_ascii=False))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
        subprocess.SubprocessError,
    ) as exc:
        p.exit(2, f"渲染未通过 · {exc}\n")


if __name__ == "__main__":
    main()
