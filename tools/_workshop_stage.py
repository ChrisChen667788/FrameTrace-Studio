"""Internal background Blender stage. Called by tools.build_workshop_blend."""

import json
import math
import sys
from pathlib import Path


def build(root):
    import bpy
    from mathutils import Vector

    if not bpy.app.background or bpy.data.filepath:
        raise ValueError("仅限全新后台进程")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 18
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 5
    sc.cycles.use_adaptive_sampling = True
    sc.render.resolution_x = 1600
    sc.render.resolution_y = 900
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.fps = 24
    sc.frame_start = 0
    sc.frame_end = 96
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.length_unit = "MILLIMETERS"
    sc.world = bpy.data.worlds.new("Studio")
    if bpy.app.version < (5, 0, 0):
        sc.world.use_nodes = True
    bg = sc.world.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.13, 0.17, 0.23, 1)
    bg.inputs[1].default_value = 0.45
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"

    def aim(obj, target):
        obj.rotation_euler = (
            (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
        )

    def mat(name, color, metal=0.02, rough=0.4):
        m = bpy.data.materials.new(name)
        m.diffuse_color = (*color, 1.0)
        if bpy.app.version < (5, 0, 0):
            m.use_nodes = True
        pr = m.node_tree.nodes.get("Principled BSDF")
        pr.inputs["Base Color"].default_value = (*color, 1)
        pr.inputs["Metallic"].default_value = metal
        pr.inputs["Roughness"].default_value = rough
        return m

    face = mat("Brushed planes", (0.58, 0.646, 0.71), 0.83, 0.255)
    edge = mat("Lathed surfaces", (0.43, 0.50, 0.585), 0.85, 0.24)
    bore = mat("Bore", (0.25, 0.29, 0.348), 0.8, 0.32)
    for holes, x in [(6, -0.076), (9, 0.076)]:
        folder = root / f"{holes}H"
        prev = set(sc.objects)
        bpy.ops.import_scene.gltf(filepath=str(folder / "part.glb"))
        (ob,) = [o for o in sc.objects if o not in prev and o.type == "MESH"]
        ob.name = f"FT401_{holes}H"
        # The engineering mesh is Z-up. Undo the default glTF basis change.
        ob.rotation_mode = "XYZ"
        ob.rotation_euler = (-math.pi / 2, 0, 0)
        ob.location.x = x
        bpy.context.view_layer.update()
        vs = [ob.matrix_world @ v.co for v in ob.data.vertices]
        if min(v.z for v in vs) < -1e-5:
            raise ValueError("接管朝向错误")
        spans = [
            1000 * (max(v[i] for v in vs) - min(v[i] for v in vs)) for i in range(3)
        ]
        print("SPAN", holes, spans, len(ob.data.polygons), flush=True)
        if max(abs(a - b) for a, b in zip(spans, [120, 120, 80])) >= 0.05:
            raise ValueError("接管外廓超差")
        if (
            len(ob.data.polygons)
            != json.loads((folder / "part.json").read_text())["mesh"]["triangles"]
        ):
            raise ValueError("三角面计数不符")
        ob["drawing_parameters"] = json.dumps(
            json.loads((folder / "parameters.json").read_text()), sort_keys=True
        )
        for j, slot in enumerate(ob.material_slots):
            name = slot.material.name.split(".")[0]
            slot.material = {"Face": face, "Edge": edge, "Bores": bore}[name]
        ob["manufacturing_approved"] = False
    bpy.ops.mesh.primitive_plane_add(size=40, location=(0, 0, -0.00001))
    floor = bpy.context.object
    floor.name = "Studio Ground"
    floor.data.materials.append(mat("Basalt", (0.012, 0.022, 0.037), 0.14, 0.65))

    def light(name, location, w, h, power, col):
        lamp = bpy.data.lights.new(name, type="AREA")
        lamp.energy = power
        lamp.shape = "RECTANGLE"
        lamp.size = w
        lamp.size_y = h
        lamp.color = col
        obj = bpy.data.objects.new(name, lamp)
        sc.collection.objects.link(obj)
        obj.location = location
        aim(obj, (0, 0, 0.035))

    light("Key", (-0.26, -0.15, 0.32), 0.28, 0.09, 2.8, (0.91, 0.95, 1))
    light("Silver strip", (0.25, -0.12, 0.12), 0.065, 0.35, 1.55, (1, 0.95, 0.85))
    light("Rim", (-0.065, 0.25, 0.16), 0.38, 0.028, 3.2, (0.66, 0.84, 1))
    light("Front strip", (0.015, -0.32, 0.025), 0.03, 0.255, 0.65, (0.81, 0.9, 1))
    light("Top", (0.06, 0.05, 0.49), 0.22, 0.20, 1.35, (0.85, 0.93, 1))
    bpy.ops.object.camera_add(location=(0.076, -0.47, 0.43))
    hero = bpy.context.object
    hero.name = "Comparison"
    hero.data.type = "ORTHO"
    hero.data.ortho_scale = 0.342
    hero.data.clip_start = 0.001
    aim(hero, (0, 0, 0.027))
    bpy.ops.object.camera_add(location=(0, 0, 0.47))
    top = bpy.context.object
    top.name = "Hole layout"
    top.data.type = "ORTHO"
    top.data.ortho_scale = 0.333
    top.data.clip_start = 0.001
    aim(top, (0, 0, 0))
    prev = set(sc.objects)
    bpy.ops.import_scene.gltf(filepath=str(root / "rail.gltf"))
    (cam,) = [o for o in sc.objects if o not in prev and o.type == "CAMERA"]
    cam.name = "FT461_Travel"
    track = json.loads((root / "camera-input.json").read_text())
    if track["fps"] != 24:
        raise ValueError("时基不一致")
    errs = []
    for i, [x, y, z] in enumerate(track["positions"]):
        sc.frame_set(i)
        errs.append((cam.matrix_world.translation - Vector((x, -z, y))).length)
    print("RAW_RAIL", max(errs), cam.location[:], flush=True)
    if len(errs) != 97 or max(errs) >= 1e-5:
        raise ValueError("原始轨迹不符")
    # The rail is a metre-scale handoff. Adapt it only in this presentation scene.
    bpy.ops.object.empty_add(type="PLAIN_AXES", location=(-0.18, -0.18, 0.146))
    rig = bpy.context.object
    rig.name = "Presentation scale"
    rig.scale = (0.04,) * 3
    cam.parent = rig
    bpy.ops.object.empty_add(type="SPHERE", location=(0, 0, 0.025))
    look = bpy.context.object
    look.name = "Aim"
    look.empty_display_size = 0.004
    c = cam.constraints.new("TRACK_TO")
    c.target = look
    c.track_axis = "TRACK_NEGATIVE_Z"
    c.up_axis = "UP_Y"
    cam.data.clip_start = 0.001
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36
    cam.data.lens = 32
    sc.view_settings.exposure = -1.5
    floor.data.materials[0].node_tree.nodes.get("Principled BSDF").inputs[
        "Specular IOR Level"
    ].default_value = 0.08
    sc.frame_set(0)
    sc.camera = hero
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                s = area.spaces.active
                s.clip_start = 0.001
                s.overlay.show_overlays = False
                s.region_3d.view_perspective = "CAMERA"
                s.region_3d.view_camera_zoom = 5
    bpy.ops.object.select_all(action="DESELECT")
    sc.render.filepath = "//frame-"
    bpy.ops.wm.save_as_mainfile(filepath=str(root / "FT401-461.blend"), compress=True)


if __name__ == "__main__":
    build(Path(sys.argv[sys.argv.index("--") + 1]))
