"""Render a validated list of mill frames in one persistent Cycles process."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.fusion import (
    CUTS,
    LENGTH,
    NAMES,
    moment,
    reuse_cycles_cache,
    sha,
    shutter_for,
)
from tools.blender_process_shot import device


def build(sc, folder, config):
    cfg = json.loads(config.read_bytes())
    width, spp = cfg["width"], cfg["spp"]
    if (
        width not in (640, 960, 1280, 1920, 3840)
        or type(spp) != int
        or not 1 <= spp <= 256
    ):
        raise ValueError("bad picture settings")
    frames = cfg["frames"]
    if not frames or sorted(set(frames)) != frames:
        raise ValueError("bad frame order")
    for f in frames:
        moment(f)
    render = sc.render
    if (
        sha(bpy.data.filepath) != cfg["blend"]
        or (sc.frame_start, sc.frame_end) != (1, LENGTH)
        or render.fps != 24
        or render.fps_base != 1.0
        or render.engine != "CYCLES"
        or sc.get("ft_map") != cfg["map"]
        or sc.get("ft_source") != cfg["physics"]
        or bpy.data.libraries
        or bpy.utils.blend_paths(absolute=True, packed=False)
        or sorted(m.frame for m in sc.timeline_markers if m.camera) != list(CUTS)
    ):
        raise ValueError("master does not match the job")
    device(sc, "METAL")
    render.use_persistent_data = reuse_cycles_cache(frames)
    render.resolution_percentage = 100
    render.resolution_x = width
    render.resolution_y = width * 9 // 16
    render.use_border = False
    render.image_settings.file_format = "PNG"
    render.image_settings.color_mode = "RGB"
    render.image_settings.color_depth = "16" if width >= 1920 else "8"
    render.image_settings.compression = 15
    render.film_transparent = False
    sc.cycles.samples = spp
    sc.cycles.use_denoising = True
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.02
    sc.cycles.adaptive_min_samples = min(8, spp)
    sc.cycles.use_animated_seed = False
    sc.cycles.seed = 17
    if sc.view_settings.view_transform != "AgX" or not render.use_motion_blur:
        raise ValueError("color or shutter changed")
    for f in frames:
        if (
            config.stat().st_dev != cfg["volume"]
            or folder.stat().st_dev != cfg["volume"]
        ):
            raise ValueError("volume changed")
        if (folder.parent / "PAUSE").exists():
            break
        if (
            sys.platform == "darwin"
            and "Battery Power"
            in subprocess.check_output(
                ["/usr/bin/pmset", "-g", "batt"], text=True
            ).splitlines()[0]
        ):
            (folder.parent / "PAUSE").touch()
            break
        if shutil.disk_usage(folder).free < cfg["floor"] + width**2 * 4 + 2**20:
            raise OSError("storage reserve reached")
        dest = folder / f"{f:04}.png"
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        sc.frame_set(f)
        shot, _, _ = moment(f)
        cam = sc.camera.data
        if cam.name != NAMES[shot] or not cam.dof.use_dof:
            raise ValueError("camera mismatch")
        # Avoid shutter integration across the discontinuous replay transitions.
        render.motion_blur_shutter = shutter_for(f)
        render.use_motion_blur = render.motion_blur_shutter > 0
        render.filepath = str(dest.with_suffix(".partial.png"))
        start = time.monotonic()
        if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
            raise RuntimeError("Cycles stopped")
        rec = {
            "frame": f,
            "camera": cam.name,
            "lens_mm": cam.lens,
            "focus_m": cam.dof.focus_distance,
            "fstop": cam.dof.aperture_fstop,
            "exposure": sc.view_settings.exposure,
            "shutter": render.motion_blur_shutter,
            "persistent": render.use_persistent_data,
            "seconds": time.monotonic() - start,
            "engine": render.engine,
            "device": sc.cycles.device,
            "blender": bpy.app.version_string,
            "spp_limit": spp,
            "width": width,
            "sha256": sha(render.filepath),
            "job": cfg["job"],
        }
        meta = dest.with_suffix(".partial.json")
        meta.write_text(json.dumps(rec, allow_nan=False))
        os.replace(render.filepath, dest)
        os.replace(meta, dest.with_suffix(".json"))
        print("FRAME", f, cam.name, round(rec["seconds"], 3), flush=True)


if __name__ == "__main__":
    config = Path(sys.argv[-1])
    build(bpy.context.scene, config.parent, config)
