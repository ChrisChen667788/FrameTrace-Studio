"""Offline Cycles worker for the local X209 panel. Only the imported mesh and a physical cover are visible."""

import json
import math
import sys
from pathlib import Path


def render(source, target):
    import bpy
    from mathutils import Matrix, Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=str(source))
    parts = [p for p in scene.objects if p.type == "MESH"]
    if not parts:
        raise ValueError("GLB 缺少实体")
    # Engineering coordinates in the panel GLB are XYZ metres. Undo the import conversion.
    geom = Matrix.Scale(1000, 4) @ Matrix.Rotation(-math.pi / 2, 4, "X")
    meshes = []
    for p in parts:
        p.data = p.data.copy()
        p.data.transform(geom @ p.matrix_world)
        p.parent = None
        p.matrix_world = Matrix.Identity(4)
        meshes.append((p, p.data))
    model = [v.co[:] for _, m in meshes for v in m.vertices]
    bounds = [(min(values), max(values)) for values in zip(*model, strict=True)]
    if any(
        abs(hi - lo - expected) > 0.001
        for (lo, hi), expected in zip(bounds, [160, 100, 6], strict=True)
    ):
        raise ValueError("预期为 160×100×6 的工业面板")
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 2
    scene.cycles.max_bounces = 1
    scene.cycles.use_denoising = False
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 1
    scene.render.resolution_x = 1024
    scene.render.resolution_y = 768
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.image_settings.color_depth = "8"
    scene.render.dither_intensity = 0
    scene.world = bpy.data.worlds.new("Studio")
    if bpy.app.version < (5, 0, 0):
        scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.8
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (
        0.62,
        0.76,
        0.95,
        1,
    )
    bpy.ops.object.light_add(type="SUN", rotation=(0.4, -0.2, 0.3))
    bpy.context.object.data.energy = 3.5
    bpy.ops.object.camera_add()
    cam = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 1024 / 5
    cam.data.clip_end = 1000
    scene.camera = cam
    poses = {
        "front": ((1, 0, 0), (0, 0, 1)),
        "back": ((-1, 0, 0), (0, 0, 1)),
        "right": ((0, 1, 0), (0, 0, 1)),
        "left": ((0, -1, 0), (0, 0, 1)),
        "top": ((1, 0, 0), (0, 1, 0)),
        "bottom": ((1, 0, 0), (0, -1, 0)),
    }

    def capture(name, view):
        right, up = poses[view]
        normal = Vector(right).cross(Vector(up))
        cam.matrix_world = (
            Matrix.Translation(300 * normal)
            @ Matrix((right, up, normal)).transposed().to_4x4()
        )
        scene.render.filepath = str(target / (name + ".png"))
        bpy.ops.render.render(write_still=True)

    for view in poses:
        capture(view, view)
    for obj, _ in meshes:
        obj.matrix_world = Matrix.Translation((2, 0, 0))
    capture("translated", "top")
    for obj, _ in meshes:
        obj.matrix_world = Matrix.Diagonal((-1, 1, 1, 1))
    capture("symmetric", "top")
    moved = 0
    for obj, mesh in meshes:
        obj.matrix_world = Matrix.Identity(4)
        obj.data = mesh.copy()
        for vertex in obj.data.vertices:
            p = vertex.co
            if abs(math.hypot(p.x + 68, p.y - 38) - 3.25) < 0.01:
                p.x += 1.6
                moved += 1
        obj.data.update()
    if not moved:
        raise ValueError("未找到偏移注入的孔壁")
    capture("hole_shift", "top")
    for obj, mesh in meshes:
        obj.data = mesh
    bpy.ops.mesh.primitive_cube_add(size=1, location=(68, 38, 12))
    cover = bpy.context.object
    cover.dimensions = (15, 12, 3)
    mat = bpy.data.materials.new("Temporary physical cover")
    if bpy.app.version < (5, 0, 0):
        mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (
        0.85,
        0.12,
        0.04,
        1,
    )
    cover.data.materials.append(mat)
    capture("covered", "top")
    cover.location.x += 5.5
    capture("partial", "top")
    (target / "render.json").write_text(
        json.dumps(
            {
                "engine": "CYCLES",
                "device": "CPU",
                "threads": 1,
                "version": bpy.app.version_string,
                "samples": scene.cycles.samples,
                "vertices": len(model),
                "bounds": bounds,
                "moved_vertex_count": moved,
                "px_per_mm": 5,
                "size": [1024, 768],
                "frames": 11,
                "marker_objects": 0,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    render(Path(sys.argv[-2]), Path(sys.argv[-1]))
