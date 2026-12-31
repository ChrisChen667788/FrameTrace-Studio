"""Trusted Cycles builder. Only invoked from tools.render_scene on generated files."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from time import perf_counter

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.scene_direction import camera_at, parse

N = 72
KEYS = {1: "start", 37: "hero", 72: "end"}


def rgb(s):
    def linear(x):
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    return (*(linear(c / 255) for c in bytes.fromhex(s[1:])), 1.0)


def surf(name, color, metal, rough):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    for k, v in [("Base Color", rgb(color)), ("Metallic", metal), ("Roughness", rough)]:
        shader.inputs[k].default_value = v
    mat.diffuse_color = rgb(color)
    return mat, shader


def finish_part(obj, f):
    mat, shader = surf("Machined • " + f["grain"], f["color"], f["metal"], f["rough"])
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    tree = mat.node_tree

    def node(kind, x, y):
        n = tree.nodes.new("ShaderNode" + kind)
        n.location = (x, y)
        return n

    wire = tree.links.new
    # Submillimetre highlight in the shading normal only. No displacement or cuts.
    edge = node("Bevel", -720, -300)
    edge.samples = 4
    edge.inputs["Radius"].default_value = 0.00022
    coords = node("TexCoord", -1300, 220)
    mapping = node("Mapping", -1080, 220)
    wire(coords.outputs["Generated"], mapping.inputs["Vector"])
    if f["grain"] == "turned":
        mapping.inputs["Location"].default_value = (-0.5, -0.5, -0.5)
        texture = node("TexWave", -780, 200)
        texture.wave_type = "RINGS"
        texture.rings_direction = "Z"
        texture.inputs["Scale"].default_value = 68
        texture.inputs["Distortion"].default_value = 1.5
    else:
        texture = node("TexNoise", -780, 200)
        texture.inputs["Detail"].default_value = 2
        texture.inputs["Scale"].default_value = 85
        if f["grain"] == "brushed":
            mapping.inputs["Scale"].default_value = (0.12, 2.1, 3.5)
    wire(mapping.outputs["Vector"], texture.inputs["Vector"])
    bump = node("Bump", -440, 20)
    bump.inputs["Strength"].default_value = f["strength"]
    bump.inputs["Distance"].default_value = 0.000024
    wire(texture.outputs["Fac"], bump.inputs["Height"])
    wire(edge.outputs["Normal"], bump.inputs["Normal"])
    wire(bump.outputs["Normal"], shader.inputs["Normal"])
    if f["grain"] == "brushed":
        shader.inputs["Anisotropic"].default_value = 0.25


def part(root, p):
    info = json.loads((root / "part.json").read_bytes())
    bpy.ops.import_scene.gltf(filepath=str(root / "part.glb"))
    (obj,) = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    obj.name = "01 • Nominal / " + str(p["step"])
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    # Workshop GLBs contain Z-up raw coordinates. Undo the glTF Y-up conversion.
    obj.rotation_mode = "XYZ"
    obj.rotation_euler.x = -math.pi / 2
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=1e-7)
    bpy.ops.mesh.normals_make_consistent(inside=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    if obj.data.has_custom_normals:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    bpy.ops.object.shade_flat()
    bpy.ops.object.shade_smooth_by_angle(angle=math.radians(36))
    v = np.array([tuple(pt.co) for pt in obj.data.vertices])
    dims = np.ptp(v, axis=0)
    if not np.allclose(1000 * dims, info["size_mm"], atol=0.03, rtol=0):
        raise ValueError("导入轴向或尺寸异常")
    origin = (v.min(0) + v.max(0)) / 2
    obj.location = (-origin[0], -origin[1], -v[:, 2].min())
    obj["source_step_sha256"] = info["step_sha256"]
    return obj, v - origin, dims


def studio(stage, s, size):
    s.world = bpy.data.worlds.new("Soft fill")
    s.world.use_nodes = True
    sky = s.world.node_tree.nodes.get("Background")
    sky.inputs["Color"].default_value = (0.70, 0.8, 1, 1)
    sky.inputs["Strength"].default_value = stage["world"]
    floor = surf("Studio floor", stage["base"], 0.08, 0.49)[0]
    disk = stage["style"] != "floor"
    bpy.ops.mesh.primitive_plane_add(
        size=size * 220, location=(0, 0, -size * 0.09 if disk else 0)
    )
    ground = bpy.context.object
    ground.name = "02 • Ground"
    ground.data.materials.append(floor)
    if not disk:
        return
    for name, z, h, r, mat in [
        ("Podium", -0.046, 0.092, 0.82, surf("Surface", stage["base"], 0.35, 0.34)[0]),
        (
            "Trim",
            -0.028,
            0.006,
            0.821,
            surf("Fine trim", stage["accent"], 0.45, 0.24)[0],
        ),
    ]:
        bpy.ops.mesh.primitive_cylinder_add(
            vertices=192, radius=r * size, depth=h * size, location=(0, 0, z * size)
        )
        obj = bpy.context.object
        obj.name = name
        obj.data.materials.append(mat)
        if name == "Podium":
            bev = obj.modifiers.new("Stage edge", "BEVEL")
            bev.width = 0.003 * size
            bev.segments = 4
        elif stage["style"] == "halo":
            b = mat.node_tree.nodes.get("Principled BSDF")
            b.inputs["Emission Color"].default_value = rgb(stage["accent"])
            b.inputs["Emission Strength"].default_value = 1.5


def ray(az, el):
    a, e = math.radians(az), math.radians(el)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))


def lights(plan, target, size):
    for name, (az, el, power, w, h, color) in zip(
        ("Key", "Fill", "Rim"), plan["lights"], strict=True
    ):
        direction = ray(az + plan["camera"][1][0], el)
        bpy.ops.object.light_add(type="AREA", location=target + direction * size * 2.45)
        lamp = bpy.context.object
        lamp.name = "03 • " + name
        lamp.data.shape = "RECTANGLE"
        lamp.data.size = w * size
        lamp.data.size_y = h * size
        lamp.data.energy = power * size**2 * 74
        lamp.data.color = rgb(color)[:3]
        lamp.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()


def animate(s, plan, target, v, obj, root):
    bpy.ops.object.camera_add()
    cam = s.camera = bpy.context.object
    cam.name = "04 • Orbit"
    cam.data.clip_start = 0.002
    cam.data.clip_end = 60
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    path = []
    for k in range(1, N + 1):
        t = (k - 1) / 72 if k <= 37 else 0.5 + (k - 37) / 70
        az, el, lens, fill = camera_at(plan["camera"], t)
        direction = ray(az, el)
        q = (-direction).to_track_quat("-Z", "Y")
        local = v @ np.array(q.to_matrix())
        scale = np.array([lens / 36, lens / (36 * 9 / 16)])
        extent = np.abs(local[:, :2]) * scale * 2
        distance = float((extent.max(1) / fill + local[:, 2]).max())
        uv = 0.5 + local[:, :2] * scale * (1, -1) / (distance - local[:, 2, None])
        if uv.min() < 0.055 or uv.max() > 0.945:
            raise ValueError("画幅超出安全范围")
        cam.location = target + direction * distance
        cam.rotation_euler = q.to_euler()
        cam.data.lens = lens
        cam.keyframe_insert("location", frame=k)
        cam.keyframe_insert("rotation_euler", frame=k)
        cam.data.keyframe_insert("lens", frame=k)
        path.append(
            {
                "frame": k,
                "azimuth": az,
                "elevation": el,
                "lens": lens,
                "fill": fill,
                "position": list(cam.location),
                "bbox": [*uv.min(0), *uv.max(0)],
            }
        )
        if k in KEYS:
            s.timeline_markers.new(KEYS[k], frame=k)
            projection = {
                "vertices": uv.round(7).tolist(),
                "faces": [list(f.vertices) for f in obj.data.loop_triangles],
            }
            (root / (KEYS[k] + ".projection.json")).write_text(
                json.dumps(projection, separators=(",", ":"))
            )
    return path


def render(s, root, frame, file, width, samples):
    start = perf_counter()
    s.frame_set(frame)
    s.render.resolution_x = width
    s.render.resolution_y = width * 9 // 16
    s.cycles.samples = samples
    s.render.filepath = str(root / (file + ".png"))
    bpy.ops.render.render(write_still=True)
    return round(perf_counter() - start, 3)


def main():
    root = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    p = json.loads((root / "settings.json").read_bytes())
    plan = parse((root / "direction.json").read_text(encoding="utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    s = bpy.context.scene
    s.render.engine = "CYCLES"
    s.cycles.use_adaptive_sampling = False
    s.cycles.use_denoising = True
    s.cycles.denoiser = "OPENIMAGEDENOISE"
    s.cycles.max_bounces = 5
    s.cycles.seed = 41
    s.render.use_persistent_data = True
    s.render.image_settings.file_format = "PNG"
    s.render.image_settings.color_mode = "RGB"
    s.render.resolution_percentage = 100
    s.render.fps = 24
    s.frame_start, s.frame_end = 1, N
    s.view_settings.view_transform = "AgX"
    device = p["device"]
    if device != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = device
        prefs.refresh_devices()
        for d in prefs.devices:
            d.use = d.type == device
        if not any(d.use for d in prefs.devices):
            raise ValueError("指定设备不可用")
        s.cycles.device = "GPU"
    obj, v, dims = part(root, p)
    obj.data.calc_loop_triangles()
    finish_part(obj, plan["finish"])
    size = max(dims)
    target = Vector((0, 0, dims[2] / 2))
    studio(plan["stage"], s, size)
    lights(plan, target, size)
    path = animate(s, plan, target, v, obj, root)
    s.frame_set(37)
    s.render.resolution_x = p["width"]
    s.render.resolution_y = p["width"] * 9 // 16
    s.cycles.samples = p["samples"]
    s.render.filepath = "//renders/frame-"
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "scene.blend"))
    report = {
        "blender": bpy.app.version_string,
        "device": device,
        "size_mm": (dims * 1000).tolist(),
        "vertices": len(v),
        "triangles": len(obj.data.loop_triangles),
        "motion": path,
        "times": {},
    }
    for seq, name in KEYS.items():
        report["times"][name] = render(s, root, seq, name, p["width"], p["samples"])
    (root / "scene.json").write_text(json.dumps(report, indent=2))
    if p["motion"]:
        (root / "frames").mkdir()
        times = [
            render(s, root, k, f"frames/{k:04d}", p["film_width"], p["film_samples"])
            for k in range(1, N + 1)
        ]
        report["times"]["motion"] = times
        (root / "scene.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
