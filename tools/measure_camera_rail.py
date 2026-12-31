"""Run inside Blender after loading a trusted handoff; no external IO except the two explicit paths."""

import json
import sys
from pathlib import Path


def measure(reference, output):
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    scene = bpy.context.scene
    scene.render.resolution_x = 1920
    scene.render.resolution_y = 1080
    rows = []
    for cam in reference["cameras"]:
        scene.frame_set(cam["frame"])
        scene.camera = scene.objects[cam["name"]]
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        camera = scene.camera.evaluated_get(graph)
        opt = camera.data
        if opt.type != "PERSP":
            raise ValueError("射线核查只支持透视相机")
        origin = camera.matrix_world.translation
        acquisition = {
            "lens_mm": opt.lens,
            "sensor_mm": [opt.sensor_width, opt.sensor_height],
            "clip": [opt.clip_start, opt.clip_end],
            "focus": opt.dof.focus_distance,
            "shutter": scene.render.motion_blur_shutter,
            "unit_m": scene.unit_settings.scale_length,
            "fps": scene.render.fps / scene.render.fps_base,
        }
        points = []
        for m in reference["markers"]:
            target = Vector(m["xyz"])
            x, y, z = world_to_camera_view(scene, camera, target)
            if z <= 0:
                raise ValueError("标记位于相机后方")
            vector = target - origin
            start = origin + vector * (opt.clip_start / z)
            hit, pos, _, _, obj, _ = scene.ray_cast(
                graph,
                start,
                vector.normalized(),
                distance=max(0.0, (target - start).length - 1e-5),
            )
            first, point, _, _, surface, _ = scene.ray_cast(
                graph,
                start,
                vector.normalized(),
                distance=(target - start).length + 1e-4,
            )
            points.append(
                {
                    "id": m["id"],
                    "part": m["part"],
                    "xy": [x * 1920, (1 - y) * 1080],
                    "depth": z,
                    "occluder": obj.name if hit else None,
                    "front_gap": (target - pos).length if hit else 0.0,
                    "surface": surface.name if first else None,
                    "distance_to_sample": (target - point).length if first else None,
                }
            )
        rows.append(
            {
                "name": scene.camera.name,
                "frame": scene.frame_current,
                "revision": reference["revision"],
                "points": points,
                "acquisition": acquisition,
            }
        )
    with output.open("x", encoding="utf-8") as f:
        json.dump(dict(reference, observations=rows), f, allow_nan=False)


if __name__ == "__main__":
    source, destination = sys.argv[sys.argv.index("--") + 1 :]
    measure(json.loads(Path(source).read_bytes()), Path(destination))
