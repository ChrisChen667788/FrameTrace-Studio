"""Optional mesh-level checks on a freshly reopened demonstration project.

Only the identified gear pair or the detached rotor and its display supports
are covered. This is a sampled triangle-surface check, not solid CCD.
"""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils.bvhtree import BVHTree


def evaluated_mesh(obj):
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        return [v.co.copy() for v in mesh.vertices], [
            tuple(f.vertices) for f in mesh.polygons
        ]
    finally:
        evaluated.to_mesh_clear()


def geometry(obj):
    verts, faces = evaluated_mesh(obj)

    def snapshot():
        mat = obj.matrix_world
        return BVHTree.FromPolygons([mat @ v for v in verts], faces)

    return snapshot


def gear_pair(scene, rig):
    ring, gear = rig["rotors"]
    names = ["大齿圈 · 参考齿形", "小齿轮 · 双支承"]
    if names[0] not in ring["parts"] or names[1] not in gear["parts"]:
        raise ValueError("未识别齿轮组")
    a, b = [geometry(scene.objects[k]) for k in names]
    return "gear_pair", lambda: len(a().overlap(b())), {}


def support_pairs(scene, rig):
    (rotor,) = rig["rotors"]
    by_material = {
        scene.objects[k].active_material.name: scene.objects[k] for k in rotor["parts"]
    }
    shafts = [geometry(by_material[k]) for k in ("steel", "dark")]
    blades = by_material["blade"]
    cx, cy, cz = scene.objects[rotor["name"]].matrix_world.translation
    # At frame 1 the rotor's object coordinates are world coordinates in this rig.
    verts = [blades.matrix_world @ v for v in evaluated_mesh(blades)[0]]
    r = max(math.hypot(v.y - cy, v.z - cz) for v in verts)
    bounds = [
        (min(v.x for v in verts), max(v.x for v in verts)),
        (cy - r, cy + r),
        (cz - r, cz + r),
    ]
    fixed = []
    candidates = 0
    for obj in scene.objects:
        if obj.type != "MESH" or obj.hide_render or obj.name in rotor["parts"]:
            continue
        pts, faces = evaluated_mesh(obj)
        coords = [obj.matrix_world @ v for v in pts]
        fixed.append(BVHTree.FromPolygons(coords, faces))
        for face in faces:
            if all(
                max(coords[j][k] for j in face) >= lo
                and min(coords[j][k] for j in face) <= hi
                for k, (lo, hi) in enumerate(bounds)
            ):
                candidates += 1
    if not fixed or candidates:
        raise ValueError(f"叶列扫掠包围盒需要人工复查，候选面数 {candidates}")

    def sample():
        meshes = [fn() for fn in shafts]
        return sum(len(rot.overlap(st)) for rot in meshes for st in fixed)

    return (
        "shaft_vs_fixed",
        sample,
        {
            "stationary_meshes": len(fixed),
            "blade_sweep_candidates": candidates,
            "shaft_center": [cx, cy, cz],
        },
    )


def inspect(root):
    check = json.loads((root / "check.json").read_bytes())
    raw = (root / "assembly.json").read_bytes()
    project = root / "scene.blend"
    with project.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    if (
        digest != check["blend_sha256"]
        or hashlib.sha256(raw).hexdigest() != check["manifest_sha256"]
    ):
        raise ValueError("复开之后工程或清单发生变化")
    plan = json.loads(raw)
    bpy.ops.wm.open_mainfile(filepath=str(project), load_ui=False, use_scripts=False)
    s = bpy.context.scene
    s.frame_set(1)
    routine = {"mill": gear_pair, "turbine": support_pairs}[plan["settings"]["kind"]]
    label, sample, extra = routine(s, plan["rig"])
    rows = []
    for h in range(2 * plan["frames"] - 1):
        idx, sub = divmod(h, 2)
        s.frame_set(idx + 1, subframe=sub / 2)
        rows.append({"frame": 1 + h / 2, "overlapping_faces": sample()})
    return {
        "source_blend_sha256": digest,
        "comparison": label,
        **extra,
        "samples": rows,
        "clear_at_samples": all(r["overlapping_faces"] == 0 for r in rows),
    }


if __name__ == "__main__":
    (folder,) = sys.argv[sys.argv.index("--") + 1 :]
    result = inspect(Path(folder))
    with (Path(folder) / "contacts.json").open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
    if not result["clear_at_samples"]:
        raise ValueError("检测到三角面相交，请检查 contacts.json")
    print(result["comparison"], len(result["samples"]), "samples verified")
