"""Runs inside Blender in a fresh background process. Frame numbers here are one-based."""

import json
import math
import sys
from pathlib import Path

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

action, folder = sys.argv[sys.argv.index("--") + 1 :]
root = Path(folder)
d = json.loads((root / "plan.json").read_bytes())
scene = bpy.context.scene
subject = scene.objects[d["object"]]
w, h = d["resolution"]
name = "FT.MeasuredRig"


def included(collection):
    if collection.hide_render:
        return False
    return subject.name in collection.objects or any(
        included(child) for child in collection.children
    )


if (
    subject.type != "MESH"
    or not len(subject.data.polygons)
    or subject.hide_render
    or not included(scene.collection)
    or subject.name not in bpy.context.view_layer.objects
):
    raise ValueError("目标不在可用场景内")


def anchor():
    deps = bpy.context.evaluated_depsgraph_get()
    return subject.evaluated_get(deps).matrix_world @ Vector(d["anchor"])


def silhouette(cam, origin, deps, side=11):
    """Sample the evaluated mesh separately from the scene, including its holes."""
    mesh = subject.evaluated_get(deps)
    inv = mesh.matrix_world.inverted()
    local_origin = inv @ origin
    bounds = [
        world_to_camera_view(scene, cam, mesh.matrix_world @ Vector(c))
        for c in mesh.bound_box
    ]
    lens = cam.data
    projected = {"rays": 0, "covered": 0, "outside": 0, "unresolved": 0, "objects": {}}
    if min(v.z for v in bounds) <= lens.clip_start:
        return {**projected, "inconclusive": True, "reason": "near_plane"}
    xmin, xmax = min(v.x for v in bounds), max(v.x for v in bounds)
    ymin, ymax = min(v.y for v in bounds), max(v.y for v in bounds)
    frame = lens.view_frame(scene=scene)
    left, right = min(v.x for v in frame), max(v.x for v in frame)
    bottom, top = min(v.y for v in frame), max(v.y for v in frame)
    rotation = cam.matrix_world.to_quaternion()
    for i in range(side):
        x = xmin + (xmax - xmin) * (i + 0.5) / side
        for j in range(side):
            y = ymin + (ymax - ymin) * (j + 0.5) / side
            local = Vector(
                (left + x * (right - left), bottom + y * (top - bottom), frame[0].z)
            )
            ray = rotation @ local.normalized()
            ok, point, _, _ = mesh.ray_cast(
                local_origin, (inv.to_3x3() @ ray).normalized()
            )
            if not ok:
                continue
            projected["rays"] += 1
            distance = (mesh.matrix_world @ point - origin).length
            z = -local.normalized().z
            if not (
                0 <= x < 1
                and 0 < y <= 1
                and lens.clip_start < distance * z < lens.clip_end
            ):
                projected["outside"] += 1
                continue
            near = lens.clip_start / z
            hit, loc, _, _, obj, _ = scene.ray_cast(
                deps,
                origin + near * ray,
                ray,
                distance=distance - near + max(1e-5, distance * 1e-5),
            )
            if not hit:
                projected["unresolved"] += 1
            elif obj.name != subject.name:
                # A first hit is a geometric warning only. Never infer opacity from a shader.
                projected["covered"] += 1
                entry = projected["objects"].setdefault(
                    obj.name,
                    {
                        "hits": 0,
                        "first_xy": [round(x * w, 3), round((1 - y) * h, 3)],
                        "gap_scene_units": round(distance - (loc - origin).length, 6),
                        "material_review": True,
                    },
                )
                entry["hits"] += 1
    projected["inconclusive"] = not projected["rays"] or bool(projected["unresolved"])
    return projected


if action == "bake":
    if scene.objects.get(name) or any(m.camera for m in scene.timeline_markers):
        raise ValueError("已存在同名摄影机或镜头切换，请先处理副本")
    optic = bpy.data.cameras.new(name)
    optic.sensor_fit = "HORIZONTAL"
    cam = bpy.data.objects.new(name, optic)
    scene.collection.objects.link(cam)
    cam.rotation_mode = "QUATERNION"
    cam["ft_subject"] = d["subject"]
    cam["ft_object"] = d["object"]
    cam["ft_revision"] = d["revision"]
    scene.camera = cam
    scene.frame_start, scene.frame_end = 1, len(d["sequence"])
    render = scene.render
    render.resolution_x, render.resolution_y, render.resolution_percentage = w, h, 100
    render.pixel_aspect_x = render.pixel_aspect_y = 1
    render.fps, render.fps_base = d["fps"]
    scene.world = bpy.data.worlds.new("FT.Environment")
    scene.world.color = d["world"]
    for key in d["sequence"]:
        frame = key["frame"]
        scene.frame_set(frame)
        cam["ft_source_frame"] = frame
        cam.keyframe_insert(data_path='["ft_source_frame"]', frame=frame)
        center = anchor()
        offset = Vector(key["offset"])
        cam.location = center + offset
        cam.rotation_quaternion = (-offset).to_track_quat("-Z", "Y")
        optic.lens = key["focal"]
        optic.clip_start = max(0.00001, offset.length / 10000)
        optic.clip_end = max(1000, offset.length * 2)
        x, y = key["xy"]
        optic.shift_x = 0.5 - x / w
        optic.shift_y = (y - h / 2) / w
        for attr in ("location", "rotation_quaternion"):
            cam.keyframe_insert(data_path=attr, frame=frame)
        for attr in ("lens", "shift_x", "shift_y", "clip_start", "clip_end"):
            optic.keyframe_insert(data_path=attr, frame=frame)
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(
        filepath=str(root / "project.blend"), copy=True, relative_remap=True
    )
elif action == "measure":
    cam = scene.camera
    if (
        cam.name != name
        or cam["ft_object"] != subject.name
        or cam["ft_subject"] != d["subject"]
        or cam["ft_revision"] != d["revision"]
    ):
        raise ValueError("复开后主体、摄影机或修订不符")
    records = []
    for key in d["sequence"]:
        scene.frame_set(key["frame"])
        point = anchor()
        p = world_to_camera_view(scene, cam, point)
        origin = cam.matrix_world.translation
        ray = point - origin
        hit, _, _, _, obj, _ = scene.ray_cast(
            bpy.context.evaluated_depsgraph_get(),
            origin,
            ray.normalized(),
            distance=ray.length,
        )
        occluder = obj.name if hit and obj.name != subject.name else None
        xy = [p.x * w, (1 - p.y) * h]
        records.append(
            {
                "id": key["id"],
                "frame": key["frame"],
                "xy": xy,
                "px": math.dist(xy, key["xy"]),
                "delta": int(cam["ft_source_frame"]) - key["frame"],
                "offset_error": (
                    cam.matrix_world.translation - anchor() - Vector(key["offset"])
                ).length,
                "lens_error": abs(cam.data.lens - key["focal"]),
                "occluder": occluder,
                "silhouette": silhouette(
                    cam, origin, bpy.context.evaluated_depsgraph_get()
                ),
                "in_frustum": 0 <= p.x < 1
                and 0 < p.y <= 1
                and cam.data.clip_start < p.z < cam.data.clip_end,
            }
        )
    (root / "measurements.json").write_text(
        json.dumps(records, allow_nan=False), encoding="utf8"
    )
else:
    raise ValueError("未知摄影机操作")
