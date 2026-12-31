"""Blender 5.3 only. Work on a private copy, with no script supplied by a model."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.process_shot import KEYS, SHOTS, controls
from tools.blender_assembly_worker import settings


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def device(sc, backend):
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    if backend != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = backend
        prefs.refresh_devices()
        for dev in prefs.devices:
            dev.use = dev.type == backend
        if not any(d.use for d in prefs.devices):
            raise ValueError("选定渲染设备不可用")
        sc.cycles.device = "GPU"


def lights(sc, params):
    base = sc.view_settings.exposure
    sc.view_settings.exposure = base + params["ev"]
    sc.render.use_motion_blur = True
    sc.render.motion_blur_shutter = params["shutter"]
    if hasattr(sc.render, "motion_blur_position"):
        sc.render.motion_blur_position = "CENTER"
    energies = {}
    for name, swing in (
        ("Key", 0.075),
        ("Rim", 0.18),
        ("Fill", -0.08),
        ("Crown", 0.08),
    ):
        o = sc.objects.get(name)
        if not o or o.hide_render or o.type != "LIGHT":
            continue
        source = o.data.energy
        gain = params.get(name.lower(), 1.0)
        values = []
        for i in (1, 25, 49, 73, 96):
            # A travelling reflection; matching start and end levels across cuts.
            energy = source * gain * (1 + swing * math.sin(math.pi * (i - 1) / 95) ** 2)
            values.append(round(energy, 3))
            o.data.energy = energy
            o.data.keyframe_insert("energy", frame=i)
        energies[name] = values
    return {"ev": sc.view_settings.exposure, "light_watts": energies}


def compose(sc, task):
    name = task["shot"]
    if name not in SHOTS or (
        sc.frame_start,
        sc.frame_end,
        sc.render.fps,
        sc.render.fps_base,
    ) != (1, 96, 24, 1):
        raise ValueError("工程或时基不符")
    params = controls(task["controls"])
    sc.frame_set(1)
    result = {}
    if task.get("finish"):
        from tools.blender_process_finish import apply_finish

        result["finish"] = apply_finish(sc, task["finish"])
    if name == "charge":
        from tools.process_mill import setup

        # First exposed frame follows the exterior 96-frame take by one frame.
        sc.cycles.transparent_max_bounces = 24
        result["phase_offset_seconds"] = 96 / 24
        for axle in ("Mill.Drum", "Mill.Drive"):
            rotor = sc.objects[axle]
            rotor.delta_rotation_euler.x = math.tau * rotor["teaching_rpm"] * 4 / 60

        result["process"] = setup(sc)
    if name == "steam":
        from tools.process_turbine import setup

        result["process"] = setup(sc)
    result.update(lights(sc, params))
    sc.render.use_persistent_data = True
    sc.render.resolution_percentage = 100
    sc.cycles.use_denoising = True
    sc.cycles.seed = 41
    sc.cycles.use_adaptive_sampling = False
    sc.render.use_stamp = False
    sc.render.use_sequencer = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.image_settings.color_depth = "8"
    sc.render.filepath = "//renders/shot-"
    return result


def sample(sc):
    rows = []
    previous = None
    for index in range(1, 97):
        sc.frame_set(index)
        camera = sc.camera
        location = camera.matrix_world.translation
        direction = camera.matrix_world.to_quaternion()
        focus = camera.data.dof.focus_distance
        if (
            not all(
                math.isfinite(x)
                for x in [*location, *direction, focus, camera.data.lens]
            )
            or not 1 < camera.data.lens < 300
        ):
            raise ValueError("机位无效")
        if previous is not None and (location - previous).length > 1.0:
            raise ValueError("机位发生跳变")
        previous = location.copy()
        rows.append([index, *location, *direction, camera.data.lens, focus])
    return rows


def build(folder):
    task = json.loads((folder / "task.json").read_bytes())
    source = Path(bpy.data.filepath)
    if sha(source) != task["source"]:
        raise ValueError("源工程已变更")
    sc = bpy.context.scene
    device(sc, task["backend"])
    data = compose(sc, task)
    settings(sc, task["width"], task["samples"])
    data["poses"] = sample(sc)
    sc.frame_set(49)
    dest = folder / "scene.blend"
    if dest.exists():
        raise ValueError("请使用新输出目录")
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), relative_remap=True)
    data.update(
        scene=sha(dest), task=sha(folder / "task.json"), blender=bpy.app.version_string
    )
    (folder / "scene.json").write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )
    if task["draft"]:
        for k in KEYS:
            sc.frame_set(k)
            sc.render.filepath = str(folder / f"{k:04d}.png")
            bpy.ops.render.render(write_still=True)
    else:
        (folder / "frames").mkdir()
        sc.render.filepath = str(folder / "frames" / "####")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    build(Path(sys.argv[-1]))
