"""Read-only Blender check for the 401 six/nine-hole comparison and 461 camera.

Open the reference .blend in a fresh background Blender with --disable-autoexec
and --python-exit-code 2 -P this_file.py -- path/to/camera-input.json.
The input is the exported Y-up path, before the presentation rig transform.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def check_part(obj, count, graph):
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    subject = obj.evaluated_get(graph)
    mesh = subject.data
    points = [subject.matrix_world @ v.co for v in mesh.vertices]
    require(points and not subject.hide_render, f"{count} 孔接管不可见")
    center = -0.076 if count == 6 else 0.076
    for axis, lo, hi in (
        (0, center - 0.06, center + 0.06),
        (1, -0.06, 0.06),
        (2, 0, 0.08),
    ):
        actual = [v[axis] for v in points]
        require(
            abs(min(actual) - lo) < 0.00005 and abs(max(actual) - hi) < 0.00005,
            f"{count} 孔外廓、位置或朝向不符",
        )
    mesh.calc_loop_triangles()
    tree = BVHTree.FromPolygons(
        points, [tuple(t.vertices) for t in mesh.loop_triangles], all_triangles=True
    )

    def depth(radius, theta):
        start = Vector(
            (center + radius * math.cos(theta), radius * math.sin(theta), 0.1)
        )
        hit = tree.ray_cast(start, Vector((0, 0, -1)), 0.11)[0]
        return hit.z if hit is not None else None

    require(depth(0, 0) is None, f"{count} 孔接管中心不通")
    for i in range(count):
        angle = math.tau * i / count
        for r in (0.0412, 0.046, 0.0508):
            require(depth(r, angle) is None, f"{count} 孔第 {i + 1} 个安装孔不通或错位")
        for r, a, height in (
            (0.0408, angle, 0.012),
            (0.0512, angle, 0.012),
            (0.046, angle + math.pi / count, 0.012),
            (0.027, angle, 0.08),
        ):
            z = depth(r, a)
            require(
                z is not None and abs(z - height) < 0.00005,
                f"{count} 孔第 {i + 1} 个分区的盘面或管口不符",
            )
    return len(mesh.loop_triangles)


def inspect(scene, rail):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    pos = rail["positions"]
    require(
        rail["fps"] == 24
        and scene.render.fps == 24
        and scene.render.fps_base == 1
        and (scene.frame_start, scene.frame_end, scene.frame_step) == (0, 96, 1)
        and len(pos) == 97,
        "轨迹时基或帧数不符",
    )
    require(
        not bpy.data.libraries
        and not bpy.data.texts
        and not any(
            img.filepath and not img.packed_file
            for img in bpy.data.images
            if img.source == "FILE"
        ),
        "请检查外部库、脚本或未打包贴图",
    )
    camera = scene.objects["FT461_Travel"]
    require(scene.camera and scene.camera.name == "Comparison", "默认对照机位不符")
    require(scene.objects["Hole layout"].type == "CAMERA", "缺少孔位俯视机位")
    parts = [scene.objects[f"FT401_{n}H"] for n in (6, 9)]
    scene.frame_set(0)
    graph = bpy.context.evaluated_depsgraph_get()
    triangles = [check_part(obj, n, graph) for obj, n in zip(parts, (6, 9))]
    for still in (scene.camera, scene.objects["Hole layout"]):
        for obj in parts:
            for v in obj.bound_box:
                u, v_screen, depth = world_to_camera_view(
                    scene, still, obj.matrix_world @ Vector(v)
                )
                require(
                    still.data.clip_start < depth < still.data.clip_end
                    and 0 <= u <= 1
                    and 0 <= v_screen <= 1,
                    f"{still.name} 静帧构图裁切",
                )
    worst = 0.0
    margin = 1.0
    for frame, (x, y, z) in enumerate(pos):
        require(all(math.isfinite(a) for a in (x, y, z)), "轨迹含无效值")
        scene.frame_set(frame)
        expected = Vector((0.04 * x - 0.18, -0.04 * z - 0.18, 0.04 * y + 0.146))
        delta = (camera.matrix_world.translation - expected).length
        require(delta < 1e-5, f"第 {frame} 帧轨迹不符")
        worst = max(worst, delta)
        for obj in parts:
            for corner in obj.bound_box:
                point = obj.matrix_world @ Vector(corner)
                u, v, d = world_to_camera_view(scene, camera, point)
                require(
                    camera.data.clip_start < d < camera.data.clip_end,
                    f"第 {frame} 帧超出相机裁剪范围",
                )
                edge = min(u, 1 - u, v, 1 - v)
                require(edge >= 0.08, f"第 {frame} 帧构图余量不足")
                margin = min(margin, edge)
    return {
        "samples": len(pos),
        "triangles": triangles,
        "min_margin": margin,
        "max_error_m": worst,
        "manufacturing_approved": False,
        "independent_acceptance": False,
    }


def main():
    import bpy

    args = sys.argv[sys.argv.index("--") + 1 :]
    require(len(args) == 1, "请指定相机导出的 camera-input.json")
    source = Path(args[0])
    require(source.stat().st_size <= 65536, "相机文件过大")
    rail = json.loads(source.read_text(encoding="utf-8"))
    scene = bpy.context.scene
    initial = scene.frame_current
    try:
        print("FT401_461", json.dumps(inspect(scene, rail)))
    finally:
        scene.frame_set(initial)


if __name__ == "__main__":
    main()
