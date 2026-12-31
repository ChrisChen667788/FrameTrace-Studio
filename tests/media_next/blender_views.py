"""Diagnostic passes only. Run against the hinge.blend produced by blender_probe."""

import json
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Matrix, Vector

output = Path(sys.argv[-1])
scene = bpy.context.scene
scene.frame_set(12)
rig = bpy.data.objects["Pilot.hinge"]
body = bpy.data.objects["Pilot.bar"]
camera = bpy.data.objects["Pilot.camera"]
scene.camera = camera
scene.render.engine = "CYCLES"
scene.cycles.samples = 8
scene.cycles.device = "CPU"
scene.cycles.use_denoising = False
scene.render.resolution_x = 384
scene.render.resolution_y = 240
scene.render.resolution_percentage = 100
scene.render.threads_mode = "FIXED"
scene.render.threads = 2
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.render.image_settings.color_depth = "8"
scene.render.film_transparent = False
camera.data.clip_start = 0.0001
camera.data.clip_end = 2
landmark = rig.matrix_world @ Vector((0.026, 0, 0.005))
material = body.data.materials[0]
if not material.node_tree:
    material.use_nodes = True
shader = material.node_tree.nodes.get("Principled BSDF")
shader.inputs["Base Color"].default_value = (0.014, 0.13, 0.35, 1)
shader.inputs["Metallic"].default_value = 0.28
shader.inputs["Roughness"].default_value = 0.34
lamp = bpy.data.objects["Pilot.light"]
lamp.data.energy = 0.14
lamp.data.shape = "DISK"
lamp.data.size = 0.11
lamp.rotation_euler = (landmark - lamp.location).to_track_quat("-Z", "Y").to_euler()
scene.world = bpy.data.worlds.new("DiagnosticGrey")
scene.world.color = (0.038, 0.054, 0.073)
reports = {}
for mode, eye, lens in (
    ("whole", (0.026, -0.089, 0.140), 44),
    ("detail", (-0.035, -0.036, 0.080), 68),
    ("top", (0, 0, 0.105), 45),
    ("macro", (0.003, 0.006, 0.052), 105),
):
    camera.data.type = "ORTHO" if mode == "top" else "PERSP"
    camera.data.ortho_scale = 0.095
    camera.data.lens = lens
    camera.location = landmark + Vector(eye)
    camera.rotation_euler = (
        (landmark - camera.location).to_track_quat("-Z", "Y").to_euler()
    )
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    ray = camera.matrix_world.to_quaternion() @ Vector((0, 0, -1))
    hit, world, _normal, _index, obj, _mat = scene.ray_cast(deps, camera.location, ray)
    assert hit and obj.name == body.name
    error = (world - landmark).length * 1000
    assert error < 0.001
    point = world_to_camera_view(scene, camera, world)
    pixel_error = ((384 * (point.x - 0.5)) ** 2 + (240 * (point.y - 0.5)) ** 2) ** 0.5
    assert pixel_error < 0.01
    camera.data.dof.focus_distance = (camera.location - world).length
    reports[mode] = {
        "kind": camera.data.type,
        "lens_mm": lens,
        "origin": list(camera.location),
        "pick": obj.name,
        "hit": list(world),
        "error_mm": error,
        "error_px": pixel_error,
        "focus_m": camera.data.dof.focus_distance,
    }
    scene.render.filepath = str(output / (mode + ".png"))
    bpy.ops.render.render(write_still=True)
(output / "views.json").write_text(json.dumps(reports, indent=2))
# Export a pair of local diagnostic meshes with a real applied geometry correction.
for name, factor in (("rough", 1.1), ("repaired", 1)):
    mesh = body.data.copy()
    mesh.transform(Matrix.Diagonal((factor, 1, 1, 1)))
    piece = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(piece)
    bpy.ops.object.select_all(action="DESELECT")
    piece.select_set(True)
    bpy.context.view_layer.objects.active = piece
    bpy.context.view_layer.update()
    bpy.ops.export_scene.gltf(
        filepath=str(output / (name + ".glb")),
        export_format="GLB",
        use_selection=True,
        export_apply=True,
        export_materials="NONE",
        export_animations=False,
    )
    bpy.data.objects.remove(piece, do_unlink=True)
