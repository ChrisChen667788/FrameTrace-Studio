"""Sample the projected coverage of the moving meshes at the three still frames.

Intended only for the two opaque, non-instanced workshop rigs. This is a
geometric proxy; no lens blur, alpha, shading or material response is measured.
"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def projected_meshes(scene, graph, tags):
    # Rebuild one triangle tree per pose instead of querying all scene
    # objects on each ray. Vertices are evaluated in world space.
    verts, faces, labels = [], [], []
    offset = 0
    for source in scene.objects:
        if source.type != "MESH" or source.hide_render or not source.visible_camera:
            continue
        obj = source.evaluated_get(graph)
        mesh = obj.data
        mesh.calc_loop_triangles()
        if not mesh.loop_triangles:
            continue
        points = np.empty((len(mesh.vertices), 3), dtype=np.float32)
        triangles = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
        mesh.vertices.foreach_get("co", points.ravel())
        mesh.loop_triangles.foreach_get("vertices", triangles.ravel())
        mat = np.asarray(obj.matrix_world, dtype=np.float32)
        verts.append(points @ mat[:3, :3].T + mat[:3, 3])
        faces.append(triangles + offset)
        labels.extend([tags.get(source.name)] * len(triangles))
        offset += len(points)
    bvh = BVHTree.FromPolygons(
        np.concatenate(verts).tolist(),
        np.concatenate(faces).tolist(),
        all_triangles=True,
    )
    return bvh, labels


def measure(root):
    project = root / "scene.blend"
    manifest = root / "assembly.json"
    check = json.loads((root / "check.json").read_bytes())
    with project.open("rb") as f:
        file_hash = hashlib.file_digest(f, "sha256").hexdigest()
    raw = manifest.read_bytes()
    if (
        file_hash != check["blend_sha256"]
        or hashlib.sha256(raw).hexdigest() != check["manifest_sha256"]
    ):
        raise ValueError("复开后文件发生变化")
    doc = json.loads(raw)
    bpy.ops.wm.open_mainfile(filepath=str(project), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    tags = {}
    if doc["settings"]["kind"] == "mill":
        drum, drive = doc["rig"]["rotors"]
        tags.update(dict.fromkeys(drum["parts"], "drum"))
        tags.update(dict.fromkeys(drive["parts"], "drive"))
        tags["大齿圈 · 参考齿形"] = "ring"
        tags["小齿轮 · 双支承"] = "pinion"
    else:
        (rotor,) = doc["rig"]["rotors"]
        for k in rotor["parts"]:
            tags[k] = (
                "blade" if scene.objects[k].active_material.name == "blade" else "shaft"
            )
    # Evaluate visible meshes even if hidden only in the viewport.
    for obj in scene.objects:
        if obj.type == "MESH":
            obj.hide_viewport = False
            obj.hide_set(obj.hide_render or not obj.visible_camera)
    bpy.context.view_layer.update()
    width, height = 160, 90
    samples = []
    for idx in (1, 49, 96):
        scene.frame_set(idx)
        graph = bpy.context.evaluated_depsgraph_get()
        camera = scene.camera.evaluated_get(graph)
        frame = camera.data.view_frame(scene=scene)
        origin = camera.matrix_world.translation
        rotation = camera.matrix_world.to_quaternion()
        left, right = min(v.x for v in frame), max(v.x for v in frame)
        low, high = min(v.y for v in frame), max(v.y for v in frame)
        hits = Counter()
        tree, labels = projected_meshes(scene, graph, tags)
        for y in range(height):
            py = high - (y + 0.5) / height * (high - low)
            for x in range(width):
                px = left + (x + 0.5) / width * (right - left)
                ray = rotation @ Vector((px, py, frame[0].z)).normalized()
                _, _, face, _ = tree.ray_cast(origin, ray, camera.data.clip_end)
                if face is not None and labels[face] is not None:
                    hits[labels[face]] += 1
        del tree, labels
        result = {
            "frame": idx,
            "moving_hits": sum(hits.values()),
            "by_group": {k: hits[k] for k in sorted(set(tags.values()))},
        }
        print("coverage", result, flush=True)
        samples.append(result)
    return {
        "scene_sha256": file_hash,
        "width": width,
        "height": height,
        "samples": samples,
    }


if __name__ == "__main__":
    for arg in sys.argv[sys.argv.index("--") + 1 :]:
        folder = Path(arg)
        report = measure(folder)
        with (folder / "coverage.json").open("x", encoding="utf-8") as target:
            json.dump(report, target, indent=2)
