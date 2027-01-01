"""Separate Blender session. Never mutate a queue, overwrite a frame or save the .blend."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

import bpy


def checksum(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main(folder):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from frametrace.fusion import reuse_cycles_cache, shutter_for

    job = json.loads((folder / "input.json").read_bytes())
    original = Path(bpy.data.filepath)
    if (
        checksum(original) != job["blend"]
        or bpy.data.libraries
        or bpy.utils.blend_paths(absolute=True, packed=False)
    ):
        raise ValueError("Unverified master or external assets")
    scene = bpy.context.scene
    render = scene.render
    if (
        scene.get("ft_map") != job["map"]
        or scene.get("ft_source") != job["physics"]
        or render.fps != 24
        or render.fps_base != 1
    ):
        raise ValueError("Wrong simulation cache or time base")
    render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    render.threads_mode = "FIXED"
    render.threads = 1
    scene.cycles.samples = job["samples"]
    scene.cycles.use_denoising = job["denoise"]
    if job["denoise"]:
        scene.cycles.denoiser = "OPENIMAGEDENOISE"
        scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    scene.cycles.use_adaptive_sampling = False
    if hasattr(scene.cycles, "denoising_use_gpu"):
        scene.cycles.denoising_use_gpu = False
    render.use_compositing = False
    render.use_sequencer = False
    render.use_border = False
    render.resolution_percentage = 100
    render.resolution_x = job["width"]
    render.resolution_y = job["height"]
    image = render.image_settings
    image.file_format = "OPEN_EXR"
    image.color_mode = "RGBA"
    image.color_depth = "32"
    image.exr_codec = "ZIP"
    if hasattr(image, "linear_colorspace_settings"):
        image.linear_colorspace_settings.name = "Linear Rec.709"
    render.use_file_extension = True
    render.use_overwrite = False
    frames = range(job["first"], job["last"] + 1)
    render.use_persistent_data = reuse_cycles_cache(frames)
    for frame in frames:
        if (
            folder.stat().st_dev != job["device"]
            or shutil.disk_usage(folder).free < job["floor"]
            or (folder / "PAUSE").exists()
        ):
            raise ValueError("Volume check or pause request")
        dest = folder / f"{frame:04}.exr"
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        scene.frame_set(frame)
        render.motion_blur_shutter = shutter_for(frame)
        render.use_motion_blur = render.motion_blur_shutter > 0
        render.filepath = str(dest)
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError("render failed")
        info = {
            "native": checksum(dest),
            "frame": frame,
            "camera": scene.camera.data.name,
            "engine": render.engine,
            "samples": scene.cycles.samples,
            "persistent": render.use_persistent_data,
            "shutter": render.motion_blur_shutter,
            "device": scene.cycles.device,
            "blender": bpy.app.version_string,
            "job": job["id"],
        }
        with dest.with_suffix(".json").open("x") as f:
            json.dump(info, f)


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
