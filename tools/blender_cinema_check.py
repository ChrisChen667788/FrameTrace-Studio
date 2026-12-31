"""Blender-only inspection of the persisted shot, independent of the camera builder."""

import itertools
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.blender_process_check import require
from tools.blender_process_shot import sha


def wet_checks(sc, cache):
    from bpy_extras.object_utils import world_to_camera_view

    projections = []
    sim = cache["particles"]
    flow = cache["fluid"]
    water = sc.objects["FT · Shallow water"]
    pivot = sc.objects["FT · Liner pivot"]
    lookup = {o["sample_id"]: o for o in sc.objects if "sample_id" in o}
    maximum = height = phase = 0.0
    checked = 0
    require(len(sim["frames"]) == len(flow["frames"]) == sc.frame_end, "模拟时基不匹配")
    for frame, (row, slurry) in enumerate(
        zip(sim["frames"], flow["frames"], strict=True), 1
    ):
        sc.frame_set(frame)
        deps = bpy.context.evaluated_depsgraph_get()
        require(
            {
                k
                for k, obj in lookup.items()
                if not obj.hide_render and not obj.hide_viewport
            }
            == {p["id"] for p in row},
            "碎片切换与求解结果不符",
        )
        for item in row:
            obj = lookup[item["id"]]
            require(obj["phase"] == item["kind"], "材质类别错误")
            require(
                not obj.hide_render and abs(obj.scale.x - item["r"]) < 1e-6,
                "球径或可见性不符",
            )
            error = math.dist(obj.matrix_world.translation, (item["x"], item["y"], 0))
            maximum = max(error, maximum)
            checked += 1
        # The first sampled post-breakage centres, not the substep contact point.
        for event in sim["events"]:
            if event["frame"] != frame:
                continue
            pair = []
            for child in event["children"]:
                pos = lookup[child].matrix_world.translation
                point = world_to_camera_view(sc, sc.camera, pos)
                if point.z > 0 and 0 <= point.x <= 1 and 0 <= point.y <= 1:
                    pair.append([child, round(point.x, 6), round(1 - point.y, 6)])
            projections.append({"parent": event["parent"], "centres": pair})
        actual = water.evaluated_get(deps).data.vertices
        for i, (x, y, b) in enumerate(
            zip(flow["x"], slurry["surface"], flow["bed"], strict=True)
        ):
            h = b if y - b < 1e-5 else y
            height = max(
                height,
                math.dist(actual[3 * i + 1].co, (x, h, 0.067)),
                math.dist(actual[3 * i + 2].co, (x, h, -0.108)),
            )
        phase = max(
            phase, abs(pivot.rotation_euler.z - sim["omega"] * (frame - 1) / 24)
        )
        up = sc.camera.matrix_world.to_quaternion() @ Vector((0, 1, 0))
        require(up.y > 0.85, "滚筒画面翻转")
    for event in sim["events"]:
        parent = lookup[event["parent"]]
        require(
            all(
                lookup[c].active_material == parent.active_material
                for c in event["children"]
            ),
            "破碎前后矿石变色",
        )
    require(max(height, maximum, phase) < 1e-5, "复开后粒子、液面或提升条偏移")
    return {
        "projected": projections,
        "center_count": checked,
        "max_center_error_m": maximum,
        "max_water_error_m": height,
        "max_angle_error_rad": phase,
        "surface_columns": len(flow["x"]),
        "events": len(sim["events"]),
    }


def shutter_arc(sc):
    # Evaluate intermediate orientations including rolls, not just frame centres.
    prior = None
    peak = 0.0
    saved = sc.frame_current
    for index in range((sc.frame_end - 1) * 4 + 1):
        sc.frame_set(1 + index // 4, subframe=(index % 4) / 4)
        q = sc.camera.matrix_world.to_quaternion().normalized()
        if prior is not None:
            peak = max(peak, 2 * math.acos(min(1, abs(prior.dot(q)))))
        prior = q
    sc.frame_set(saved)
    return peak


def check(folder):
    task = json.loads((folder / "task.json").read_bytes())
    sc = bpy.context.scene
    shot = task["shot"]
    r = sc.render
    require(
        (sc.frame_start, sc.frame_end, r.fps, r.fps_base) == (1, task["frames"], 24, 1),
        "错误时基",
    )
    require(
        (r.resolution_x, r.resolution_y, r.resolution_percentage)
        == (task["width"], task["width"] * 9 // 16, 100),
        "分辨率不符",
    )
    require(
        sc.cycles.samples == task["samples"] and r.engine == "CYCLES",
        "采样或渲染器错误",
    )
    require(
        sc.camera.data.dof.use_dof
        and r.use_motion_blur
        and abs(r.motion_blur_shutter - (0.108 if shot == "wet" else 0.42)) < 1e-5,
        "景深或快门不符",
    )
    paths = [
        Path(f).resolve() for f in bpy.utils.blend_paths(absolute=True, packed=False)
    ]
    # Factory startup can carry an asset shelf pointer to the bundled grease pencil brush.
    brush = (
        Path(bpy.utils.system_resource("DATAFILES"))
        / "assets/brushes/essentials_brushes-gp_draw.blend"
    )
    require(
        not bpy.data.libraries and all(path == brush.resolve() for path in paths),
        "存在外部资产依赖",
    )
    report = {
        "scene": sha(folder / "scene.blend"),
        "task": sha(folder / "task.json"),
        "frames": sc.frame_end,
        "shot": shot,
        "external_paths": len(paths),
        "bundled_brush_refs": len(paths),
        "width": r.resolution_x,
        "samples": sc.cycles.samples,
        "shutter": r.motion_blur_shutter,
    }
    axes = {
        "rotor": {"FT • Turbine shaft": 6},
        "drum": {"Mill.Drum": 3.5, "Mill.Drive": -3.5 * 164 / 23},
        "wet": {},
    }[shot]
    if shot == "wet":
        report["cache"] = sha(folder / "cache.json")
        report["wet"] = wet_checks(sc, json.loads((folder / "cache.json").read_bytes()))
    else:
        fog = sc.objects.get("FT · Aerial perspective")
        require(
            fog
            and not fog.hide_render
            and any(
                n.type == "VOLUME_SCATTER" for n in fog.active_material.node_tree.nodes
            ),
            "体积散射缺失",
        )
    if shot == "rotor":
        from tools.blender_rotor_guard import inspect_rotor

        report["rotor"] = inspect_rotor(sc, [1, sc.frame_end // 2, sc.frame_end])
    positions = []
    angle = 0
    for f in range(1, sc.frame_end + 1):
        sc.frame_set(f)
        cam = sc.camera
        positions.append(tuple(cam.matrix_world.translation))
        require(
            0.1 < cam.data.dof.focus_distance < 60 and math.isfinite(cam.data.lens),
            "焦距异常",
        )
        for axis, rpm in axes.items():
            mat = sc.objects[axis].matrix_world
            predicted = (f - 1) * math.tau * rpm / 1440
            error = abs(
                math.remainder(math.atan2(mat[2][1], mat[1][1]) - predicted, math.tau)
            )
            angle = max(angle, error)
    travel = [math.dist(a, b) for a, b in itertools.pairwise(positions)]
    require(
        angle < 0.0001 and min(travel) > 0 and max(travel) < 0.6, "镜头运动或轴相位异常"
    )
    sweep = shutter_arc(sc)
    require(sweep < 0.08, "快门间隔内出现异常旋转")
    report.update(
        peak_quarter_frame_rad=sweep,
        max_axis_error_rad=angle,
        camera_distance=sum(travel),
        max_frame_step=max(travel),
    )
    return report


if __name__ == "__main__":
    root = Path(sys.argv[-1])
    report = check(root)
    with (root / "cinema-check.json").open("x") as result:
        json.dump(report, result, indent=2, allow_nan=False)
