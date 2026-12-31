"""Run inside Blender on freshly generated local projects, with autoexec disabled."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def holes(d):
    # Independently compute coordinates in the centred Blender world (metres).
    if "pcd" in d:
        n = d["count"]
        return [
            (
                math.cos(i * math.tau / n) * d["pcd"] / 2000,
                math.sin(i * math.tau / n) * d["pcd"] / 2000,
            )
            for i in range(n)
        ], d["hole"] / 2000
    return [
        (
            (col - (d["columns"] - 1) / 2 + (-0.25 if row % 2 == 0 else 0.25))
            * d["pitch"]
            / 1000,
            (row - (d["rows"] - 1) / 2) * d["row_pitch"] / 1000,
        )
        for row in range(d["rows"])
        for col in range(d["columns"])
    ], d["bore"] / 2000


def rays(mesh, eye, dimensions):
    """Intersect actual workpiece triangles, excluding the platform and ground."""
    locations, r = holes(dimensions)

    def unblocked(x, y, z):
        vec = Vector((x, y, z)) - eye
        return mesh.ray_cast(eye, vec.normalized(), vec.length)[0] is None

    ids = [
        i
        for i, (x, y) in enumerate(locations, 1)
        if unblocked(x, y, dimensions["plate"] / 1000)
    ]
    hits = total = 0
    for x, y in locations:
        for i in range(-9, 10):
            for j in range(-9, 10):
                if i * i + j * j < 100:
                    total += 1
                    hits += unblocked(x + i * r / 10, y + j * r / 10, 0)
    return ids, round(100 * hits / total, 2), total


def inspect(root):
    def read(name):
        return json.loads((root / name).read_bytes())

    report = read("quality.json")
    for name in ("scene.blend", "part.step", "part.glb", "direction.json"):
        path = root / name
        require(
            path.is_file()
            and not path.is_symlink()
            and digest(path) == report["hashes"][name],
            "工程文件或摘要不符",
        )
    plan = read("direction.json")
    dims = read("parameters.json")
    path = read("scene.json")["motion"]
    bpy.ops.wm.open_mainfile(
        filepath=str(root / "scene.blend"), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    (part,) = [o for o in scene.objects if "source_step_sha256" in o]
    require(
        not part.modifiers
        and part["source_step_sha256"] == report["hashes"]["part.step"],
        "工件来源不符或存在修改器",
    )
    require(
        scene.frame_start == 1
        and scene.frame_end == len(path) == 72
        and scene.render.fps == 24,
        "工程时间轴不符",
    )
    require(
        scene.render.engine == "CYCLES"
        and len([a for a in scene.objects if a.type == "LIGHT"]) == 3,
        "工程灯光或渲染器不符",
    )
    inputs = part.data.materials[0].node_tree.nodes["Principled BSDF"].inputs
    for k, field in (("Metallic", "metal"), ("Roughness", "rough")):
        require(
            abs(inputs[k].default_value - plan["finish"][field]) < 1e-5, "材质不一致"
        )
    vertices = [part.matrix_world @ v.co for v in part.data.vertices]
    mesh = BVHTree.FromPolygons(
        vertices, [list(f.vertices) for f in part.data.polygons]
    )
    diff = max(
        abs(v * 1000 - size)
        for v, size in zip(part.dimensions, read("part.json")["size_mm"], strict=True)
    )
    require(diff < 0.03, "包围尺寸超出实验误差")
    target = Vector((0, 0, part.dimensions.z / 2))
    stats = {}
    for k, pose in enumerate(path, 1):
        require(k == pose["frame"], "帧顺序不符")
        scene.frame_set(k)
        cam = scene.camera
        axis = cam.matrix_world.to_quaternion() @ Vector((0, 0, -1))
        require(
            math.dist(tuple(cam.location), pose["position"]) < 1e-5
            and abs(cam.data.lens - pose["lens"]) < 1e-4
            and axis.dot((target - cam.location).normalized()) > 0.99999,
            "相机偏离计划",
        )
        key = {1: "start", 37: "hero", 72: "end"}.get(k)
        if key:
            ids, rate, total = rays(mesh, cam.location, dims)
            expected = report["stills"][key]
            delta = round(abs(rate - expected["bottom_visible_pct"]), 3)
            stats[key] = {
                "visible_ids": ids,
                "exit_pct": rate,
                "rays": total,
                "delta_pp": delta,
            }
            require(
                ids == expected["visible_ids"] and delta <= 1.0,
                f"{key} 的三角网格遮挡与标称预测不符 {stats[key]}",
            )
    return {
        "project": root.name,
        "step": report["step"],
        "poses": len(path),
        "bounds_delta_mm": diff,
        "mesh": stats,
    }


if __name__ == "__main__":
    paths = [Path(x).resolve() for x in sys.argv[sys.argv.index("--") + 1 :]]
    require(len(paths) > 1, "请指定新报告路径及本地渲染目录")
    result = [inspect(p) for p in paths[1:]]
    with paths[0].open("x", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
    print("Checked", len(result), "projects")
