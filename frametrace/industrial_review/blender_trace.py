"""Create a fresh editable trace scene from the JSON returned by operation 20.

blender -b --factory-startup --disable-autoexec --python-exit-code 1 \
   --python frametrace/industrial_review/blender_trace.py -- trace.json trace.blend

No project, handler, URL or path is read from the JSON. Input coordinates are
in millimetres, Blender scene units are metres. This is a foreground layer.
"""

import json
import math
import re
import sys
from pathlib import Path


def _xyz(point):
    if (
        type(point) is not list
        or len(point) != 3
        or not all(
            type(v) in (int, float) and abs(v) <= 1000000 and math.isfinite(v)
            for v in point
        )
    ):
        raise ValueError("需要三个有限坐标，毫米坐标范围 ±1000000")
    return [v / 1000 for v in point]


def build(source: Path, destination: Path):
    import bpy

    if not bpy.app.background or bpy.data.filepath:
        raise RuntimeError("请在后台无工程模式导入")
    if (
        destination.suffix != ".blend"
        or destination.exists()
        or destination.is_symlink()
    ):
        raise ValueError("请指定未占用的新 .blend 文件")
    if source.stat().st_size > 4_000_000:
        raise ValueError("输入过大")
    report = json.loads(source.read_text(encoding="utf-8"))
    if (
        report["operation"] != 20
        or report["state"] != "review"
        or report["plate_locked"] is not True
        or report["replace_subject"] is not False
        or report["blender"]["schema"] != "frametrace.trace/1"
        or report["blender"]["position_unit"] != "mm"
        or not re.fullmatch("[a-f0-9]{64}", report["source_sha256"])
    ):
        raise ValueError("仅接受无阻断的独立示踪层")
    fps = report["fps"]
    frames = report["frames"]
    if type(fps) is not int or not 1 <= fps <= 240 or not 2 <= len(frames) <= 3001:
        raise ValueError("检查帧率和区间")
    start = frames[0]["frame"]
    keys = []
    for i, frame in enumerate(frames):
        t = frame["frame"]
        a, b = _xyz(frame["world_mm"]), _xyz(frame["camera_mm"])
        if (
            type(t) is not int
            or t != start + i
            or not 0 <= t <= 1048574
            or math.dist(a, b) < 0.00099
        ):
            raise ValueError("相机位置或时间错误")
        keys.append((t, a, b))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene["source_sha256"] = report["source_sha256"]
    scene.render.fps = fps
    scene.frame_start = start
    scene.frame_end = keys[-1][0]
    scene.render.film_transparent = True
    scene.unit_settings.system = "METRIC"
    # Track in world coordinates, leaving the original plate/project untouched.
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0015)
    marker = bpy.context.object
    marker.name = "FT.Particle"
    material = bpy.data.materials.new("FT.Trace")
    material.use_nodes = True
    tree = material.node_tree
    emission = tree.nodes.new("ShaderNodeEmission")
    emission.inputs["Color"].default_value = (1.0, 0.35, 0.06, 1.0)
    tree.links.new(emission.outputs[0], tree.nodes["Material Output"].inputs["Surface"])
    marker.data.materials.append(material)
    camera = bpy.data.objects.new("FT.Camera", bpy.data.cameras.new("FT.Camera"))
    camera.data.clip_start = 0.0001
    camera.data.clip_end = 5000
    scene.collection.objects.link(camera)
    scene.camera = camera
    aim = camera.constraints.new("TRACK_TO")
    aim.track_axis = "TRACK_NEGATIVE_Z"
    aim.up_axis = "UP_Y"
    aim.target = marker
    for t, a, b in keys:
        for obj, position in [(marker, a), (camera, b)]:
            obj.location = position
            obj.keyframe_insert("location", frame=t)
    if len(report["events"]) > 300:
        raise ValueError("节点过多")
    for point in report["events"]:
        if not re.fullmatch(r"[\w][\w-]{0,63}", point["port"]):
            raise ValueError("节点名无效")
        scene.timeline_markers.new(point["port"], frame=point["arrival"])
    scene.frame_set(start)
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(destination)):
        raise RuntimeError("导出未完成")


if __name__ == "__main__":
    src, dst = sys.argv[sys.argv.index("--") + 1 :]
    build(Path(src), Path(dst))
