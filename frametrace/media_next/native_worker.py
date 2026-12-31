"""Blender-side inventory for an explicitly trusted, self-contained .blend."""

import json
import sys
from pathlib import Path

import bpy

source, output = sys.argv[sys.argv.index("--") + 1 :]
scene = bpy.context.scene
if not bpy.data.filepath or Path(bpy.data.filepath).resolve() != Path(source).resolve():
    raise ValueError("Blender did not open the approved project")
if bpy.data.libraries or bpy.utils.blend_paths(absolute=True, packed=False):
    raise ValueError("Unpacked external dependencies")
if any(t.use_module for t in bpy.data.texts) or not any(
    o.type == "MESH" and len(o.data.polygons) > 0 and not o.hide_render
    for o in scene.objects
):
    raise ValueError("Auto-run text or no renderable mesh")
Path(output).write_text(
    json.dumps(
        {
            "version": ".".join(map(str, bpy.app.version)),
            "objects": len(scene.objects),
            "frame_start": scene.frame_start,
            "frame_end": scene.frame_end,
            "camera": bool(scene.camera),
            "autoexec": bool(
                bpy.context.preferences.filepaths.use_scripts_auto_execute
            ),
            "online": bool(bpy.app.online_access),
        }
    ),
    encoding="utf8",
)
