"""Blender-only worker. Run from an empty private profile with local plans."""

import json
import sys
from pathlib import Path

import addon_utils
import bpy

MODULE = "ft_shot_markers"


def require(ok):
    if not ok:
        raise RuntimeError("Blender add-on contract failed")


def activate(plans, version):
    path = Path("scripts/addons", MODULE + ".py").resolve()
    require(str(path.parent) in addon_utils.paths() and MODULE not in sys.modules)
    # Limit activation to the private copy, including when a bundled name collides.
    sys.path.insert(0, str(path.parent))
    module = addon_utils.enable(MODULE, default_set=False)
    require(module and Path(module.__file__).resolve() == path)
    require(module.bl_info["version"] == (version, 0, 0))
    try:
        initial = bpy.context.scene
        for plan in plans:
            require(
                bpy.ops.frametrace.shot_markers(plan=json.dumps(plan)) == {"FINISHED"}
            )
        bpy.context.window.scene = bpy.data.scenes[plans[0]["scene"]]
        bpy.data.scenes.remove(initial)
        require(
            bpy.ops.wm.save_as_mainfile(filepath=str(Path("markers.blend").resolve()))
            == {"FINISHED"}
        )
    finally:
        addon_utils.disable(MODULE, default_set=False)
    require(not addon_utils.check(MODULE)[1])


def main():
    action = sys.argv[-1]
    major, minor, _ = bpy.app.version
    require(500 <= major * 100 + minor <= 599)
    require(not bpy.app.online_access)
    require(not bpy.context.preferences.filepaths.use_scripts_auto_execute)
    data = json.loads(Path("plan.json").read_text("utf-8"))
    if action == "activate":
        activate(data["plans"], data["version"])
    else:
        require(action == "reopen" and MODULE not in sys.modules)
        require(Path(bpy.data.filepath) == Path("markers.blend").resolve())
    scenes = {
        scene.name: {
            "frames": scene.frame_end,
            "first": scene.frame_start,
            "fps": scene.render.fps / scene.render.fps_base,
            "markers": sorted((m.frame, m.name) for m in scene.timeline_markers),
        }
        for scene in bpy.data.scenes
    }
    Path(action + ".json").write_text(
        json.dumps({"blender": bpy.app.version_string, "scenes": scenes}), "utf-8"
    )


if __name__ == "__main__":
    main()
