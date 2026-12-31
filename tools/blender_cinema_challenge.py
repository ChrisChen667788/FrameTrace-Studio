"""Fresh-process worker. Alter only an in-memory copy of one trusted rotor scene."""

import json
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.blender_process_shot import device


def _tree(obj, deps):
    evaluated = obj.evaluated_get(deps)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        points = [evaluated.matrix_world @ v.co for v in mesh.vertices]
        triangles = [tuple(t.vertices) for t in mesh.loop_triangles]
        tree = BVHTree.FromPolygons(points, triangles, all_triangles=True)
        return tree, points, triangles
    finally:
        evaluated.to_mesh_clear()


def _intrusion(scene, subject):
    # A deliberately misplaced support pierces multiple rows of rotating blades.
    bpy.ops.mesh.primitive_cylinder_add(
        radius=0.173, depth=2.8, vertices=64, location=(0.30, 4.03, 1.50)
    )
    pier = bpy.context.object
    material = bpy.data.materials.new("FT challenge support")
    material.use_nodes = True
    shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Base Color"].default_value = (0.79, 0.19, 0.028, 1)
    shader.inputs["Metallic"].default_value = 0.46
    pier.data.materials.append(material)
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    tree, points, triangles = _tree(subject, deps)
    other, _, _ = _tree(pier, deps)
    hits = tree.overlap(other)
    if not hits:
        raise ValueError("未能在本机位形成已知穿模样本")
    # Bound projected vertices of the intersecting blade faces, not depth-tested visibility.
    indices = {v for face, _ in hits for v in triangles[face]}
    xy = [world_to_camera_view(scene, scene.camera, points[i]) for i in indices]
    region = [
        min(p.x for p in xy),
        1 - max(p.y for p in xy),
        max(p.x for p in xy),
        1 - min(p.y for p in xy),
    ]
    return {
        "triangle_pairs": len(hits),
        "blade_faces": len({i for i, _ in hits}),
        "bounds_2d": [max(0, min(1000, round(v * 1000))) for v in region],
    }


def _plastic(subject):
    old = bpy.data.materials["blade"]
    old_shader = next(n for n in old.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    if old_shader.inputs["Metallic"].is_linked:
        raise ValueError("原有金属度非标量")
    metallic = old_shader.inputs["Metallic"].default_value
    new = bpy.data.materials.new("FT challenge polymer")
    new.use_nodes = True
    shader = next(n for n in new.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Metallic"].default_value = 0
    shader.inputs["Roughness"].default_value = 0.64
    shader.inputs["Base Color"].default_value = (0.035, 0.55, 0.18, 1)
    slot = next(s for s in subject.material_slots if s.material == old)
    slot.link = "OBJECT"
    slot.material = new
    return {
        "before": metallic,
        "after": shader.inputs["Metallic"].default_value,
        "roughness": shader.inputs["Roughness"].default_value,
    }


def inject(scene, case):
    subjects = [
        o
        for o in scene.objects
        if o.type == "MESH"
        and not o.hide_render
        and any(s.material == bpy.data.materials["blade"] for s in o.material_slots)
    ]
    if len(subjects) != 1:
        raise ValueError("需要单个动叶组")
    if case == "geometry":
        return _intrusion(scene, subjects[0])
    if case == "material":
        return _plastic(subjects[0])
    if case == "composition":
        data = scene.camera.data
        dof = data.dof
        before = dof.focus_distance
        if not dof.use_dof or dof.focus_object:
            raise ValueError("需要直接设置焦距的景深镜头")
        # Source camera tracks focus distance. Override it for the whole shutter interval.
        data.animation_data_clear()
        dof.focus_distance = 0.27
        return {
            "before": before,
            "after": dof.focus_distance,
            "f_stop": dof.aperture_fstop,
        }
    if case == "lighting":
        before = scene.view_settings.exposure
        scene.view_settings.exposure += 8
        return {"before": before, "after": scene.view_settings.exposure}
    if case != "control":
        raise ValueError("未知挑战")
    return {}


def main():
    target = Path(sys.argv[sys.argv.index("--") + 1])
    case = target.name
    scene = bpy.context.scene
    scene.frame_set(24)
    proof = inject(scene, case)
    device(scene, "METAL")
    scene.render.resolution_x = 640
    scene.render.resolution_y = 360
    scene.render.resolution_percentage = 100
    scene.cycles.samples = 4
    scene.cycles.seed = 138
    scene.cycles.use_adaptive_sampling = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.filepath = str(target / "frame.png")
    bpy.ops.render.render(write_still=True)
    with (target / "evidence.json").open("x", encoding="utf-8") as out:
        json.dump(
            {
                "case": case,
                "blender": bpy.app.version_string,
                "frame": scene.frame_current,
                "samples": scene.cycles.samples,
                "device": scene.cycles.device,
                "proof": proof,
            },
            out,
            indent=2,
            allow_nan=False,
        )


if __name__ == "__main__":
    main()
