"""Offline Cycles pass for a trusted assembly copy or a generated mill slice."""

import json
import sys
from math import radians
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.blender_process_shot import device

COOL = (0.29, 0.67, 1)
GOLD = (1, 0.39, 0.105)


def aim(obj, target):
    obj.rotation_euler = (
        (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
    )


def add(name, data, loc):
    o = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(o)
    o.location = loc
    return o


def light(name, loc, target, tint, power, width, height=None):
    data = bpy.data.lights.new(name, "AREA")
    data.shape = "RECTANGLE"
    data.color = tint
    data.energy = power
    data.size = width
    data.size_y = height or width
    obj = add(name, data, loc)
    aim(obj, target)
    return obj


def shafts(sc, scale, focus):
    # Homogeneous bounded haze behind the assembly, lit through separated bays.
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, -5.8 * scale, 4.8 * scale))
    fog = bpy.context.object
    fog.scale = (13 * scale, 5 * scale, 4.7 * scale)
    fog.name = "FT · Aerial perspective"
    fog.display_type = "WIRE"
    mat = bpy.data.materials.new("FT · Suspended dust")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    mist = nt.nodes.new("ShaderNodeVolumeScatter")
    mist.inputs["Density"].default_value = 0.022 / scale
    mist.inputs["Anisotropy"].default_value = 0.39
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    out.location = (280, 0)
    nt.links.new(mist.outputs[0], out.inputs["Volume"])
    fog.data.materials.append(mat)
    sc.cycles.volume_bounces = 1
    for j in range(4):
        data = bpy.data.lights.new("FT · Window beam", "SPOT")
        data.energy = 35300 * scale**2
        data.color = COOL
        data.spot_size = radians(11)
        data.spot_blend = 0.4
        data.shadow_soft_size = 0.085 * scale
        p = (-6.5 + 3 * j) * scale
        o = add("FT · Loft", data, (p, -8 * scale, 8 * scale))
        aim(o, (p + 3 * scale, -2 * scale, 0))
    # Practical strip lights add elongated glints to the turned metal.
    for j in range(-3, 4):
        p = (j * 3.5 * scale, -9 * scale, (4.4 + 0.35 * (j % 2)) * scale)
        lamp = light("FT · Bay", p, focus, GOLD, 52 * scale**2, 2 * scale, 0.05 * scale)
        lamp.data.spread = radians(115)
        bpy.ops.mesh.primitive_cube_add(size=1, location=(p[0], p[1] - 0.1, p[2]))
        bar = bpy.context.object
        bar.scale = (2 * scale, 0.05 * scale, 0.05 * scale)
        bar.name = "FT · Sodium strip"
        if not j + 3:
            bulb = bpy.data.materials.new("FT · Sodium glass")
            bulb.use_nodes = True
            bs = next(n for n in bulb.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
            bs.inputs["Emission Color"].default_value = (*GOLD, 1)
            bs.inputs["Emission Strength"].default_value = 12
        bar.data.materials.append(bulb)


def polish(sc, shot, params):
    mill = shot == "drum"
    scale = 1.65 if mill else 1
    focus = Vector((0, 0, 3.35) if mill else (0, 3.35, 1.48))
    sc.world.node_tree.nodes.get("Background").inputs["Strength"].default_value = 0.065
    for obj in sc.objects:
        if obj.type == "LIGHT":
            obj.data.animation_data_clear()
            obj.data.energy *= (
                0.075 if obj.name in ("Key", "Rim", "Crown", "Fill") else 0.18
            )
    shafts(sc, scale, focus)

    def strip(name, offset, color, watts, w, h):
        return light(
            name,
            focus + Vector(offset) * scale,
            focus,
            color,
            watts * scale**2,
            w * scale,
            h * scale,
        )

    strip("FT · Skylight", (-2, 2, 4.8), (0.63, 0.80, 1), 510, 6, 0.81)
    strip("FT · Edge", (1, -3, 2.8), COOL, 1180 * params["rim"], 6, 0.34)
    strip("FT · Read", (1, 4.6, 0.3), COOL, 185 * params["fill"], 4, 1.9)
    strip("FT · Amber", (-4, -1, 1.6), GOLD, 1160 if mill else 580, 1.5, 2.4)
    sweep = strip("FT · Sweep", (3, 2, 2), (1, 0.62, 0.35), 260, 0.38, 3)
    for frame, t in ((1, 0), (sc.frame_end, 1)):
        sweep.location = focus + Vector((4.8 - 5 * t, 3.6, 2.2)) * scale
        aim(sweep, focus)
        sweep.keyframe_insert("location", frame=frame)
        sweep.keyframe_insert("rotation_euler", frame=frame)
    for mat in bpy.data.materials:
        if mat.name in (
            "blade",
            "steel",
            "bright",
            "机加工钢 · 高光",
            "铸件 · 渗碳钢",
            "筒体 · 粉尘暖灰",
        ):
            topcoat(mat, params["roughness"])
    sc.view_settings.exposure = (-1.47 if mill else -1.65) + params["ev"]


def topcoat(mat, delta):
    nt = mat.node_tree
    shader = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Coat Weight"].default_value = 0.16
    shader.inputs["Coat Roughness"].default_value = 0.21
    # Directional machining lines, mixed with the existing oxide / photo treatment.
    rough = shader.inputs["Roughness"]
    node = nt.nodes.new("ShaderNodeMath")
    node.operation = "ADD"
    node.use_clamp = True
    node.location = (shader.location.x - 185, shader.location.y + 200)
    if rough.links:
        nt.links.new(rough.links[0].from_socket, node.inputs[0])
    else:
        node.inputs[0].default_value = rough.default_value
    node.inputs[1].default_value = delta
    nt.links.new(node.outputs[0], rough)
    if mat.name == "blade":
        shader.inputs["Anisotropic"].default_value = 0.57
        shader.inputs["Base Color"].default_value = (0.54, 0.595, 0.64, 1)


def camera(sc, shot, p):
    cam = add("FT · Cinema", bpy.data.cameras.new("FT · Prime"), (0, 0, 0))
    sc.camera = cam
    d = cam.data
    d.dof.use_dof = True
    d.dof.aperture_blades = 9
    d.clip_start = 0.025
    d.clip_end = 150
    for f in range(1, sc.frame_end + 1):
        t = (f - 1) / (sc.frame_end - 1)
        u = t * 0.65 + 0.35 * (t * t * (3 - 2 * t))
        if shot == "rotor":
            loc = (4.18 - 2.92 * u, 6.51 - 0.37 * u, 2.56 - 0.46 * u)
            target = (0.89 - 1.48 * u, 3.91, 1.77)
            lens, aperture = 62, 3.4
        elif shot == "drum":
            loc = (4.4 - 7.6 * u, 16.2 - 3.5 * u, 3.08 + 2.14 * u)
            target = (0, 1.12, 3.68)
            lens, aperture = 40, 1.85
        else:
            loc = (0.30 - 0.58 * u, 0.18 - 0.14 * u, 2.31 - 0.49 * u)
            target = (0.11 - 0.3 * u, -0.34 - 0.085 * u, 0)
            lens, aperture = 42, 6.3
        cam.location = Vector(target) + (Vector(loc) - Vector(target)) * p["distance"]
        # Keep the shortest representation at the +/- pi seam. Matching integer-frame
        # poses alone does not guarantee a continuous shutter interval.
        previous = cam.rotation_euler.copy()
        aim(cam, target)
        if shot == "wet":
            # Solver gravity is -Y. Blender track-to rolls around Z at the zenith.
            z = (cam.location - Vector(target)).normalized()
            x = Vector((0, 1, 0)).cross(z).normalized()
            cam.rotation_euler = Matrix((x, z.cross(x), z)).transposed().to_euler()
        if f > 1:
            orientation = cam.rotation_euler.copy()
            orientation.make_compatible(previous)
            cam.rotation_euler = orientation
        d.lens = lens
        d.dof.aperture_fstop = aperture
        d.dof.focus_distance = (cam.location - Vector(target)).length * p["focus"]
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        d.dof.keyframe_insert("focus_distance", frame=f)


def build(folder, job):
    sc = bpy.context.scene
    shot = job["shot"]
    params = job["controls"]
    sc.frame_start = 1
    sc.frame_end = job["frames"]
    sc.render.fps = 24
    sc.render.fps_base = 1
    sc.frame_set(1)
    if shot == "wet":
        from tools.blender_wet_slice import setup

        setup(sc, folder, params)
    else:
        assert sc.objects.get("Mill.Drum" if shot == "drum" else "FT • Turbine shaft")
        polish(sc, shot, params)
    camera(sc, shot, params)
    sc.render.resolution_x = job["width"]
    sc.render.resolution_y = job["width"] * 9 // 16
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.image_settings.color_depth = "8"
    sc.render.image_settings.compression = 18
    sc.render.use_motion_blur = True
    sc.render.motion_blur_shutter = 0.42 if shot != "wet" else 0.108
    sc.render.film_transparent = False
    sc.render.filepath = "//frames/"
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    device(sc, job["backend"])
    sc.cycles.samples = job["samples"]
    sc.cycles.seed = 138
    sc.cycles.max_bounces = 5
    sc.cycles.sample_clamp_indirect = 4
    sc.cycles.use_denoising = True
    sc.cycles.use_adaptive_sampling = False
    sc.render.use_persistent_data = True
    sc.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(folder / "scene.blend"), compress=True)


def main():
    folder = Path(sys.argv[sys.argv.index("--") + 1]).resolve()
    job = json.loads((folder / "task.json").read_text())
    if "reopen" not in sys.argv:
        build(folder, job)
    else:
        sc = bpy.context.scene
        device(sc, job["backend"])
        assert (
            sc.render.resolution_x == job["width"]
            and sc.cycles.samples == job["samples"]
        )
        for frame in job["selected"]:
            sc.frame_set(frame)
            sc.render.filepath = str(folder / "frames" / f"{frame:04d}.png")
            bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
