"""FrameTrace Blender add-on. No project files, network or user preferences."""

import json

import bpy

bl_info = {
    "name": "FrameTrace Shot Markers",
    "author": "FrameTrace",
    "version": (2, 0, 0),
    "blender": (5, 0, 0),
    "category": "Animation",
}


class FT_OT_shot_markers(bpy.types.Operator):
    """Create a new 24 fps storyboard scene without changing existing shots."""

    bl_idname = "frametrace.shot_markers"
    bl_label = "FrameTrace Shot Markers"
    plan: bpy.props.StringProperty(options={"SKIP_SAVE"})

    def execute(self, context):
        data = json.loads(self.plan)
        scene = bpy.data.scenes.new(data["scene"])
        scene.render.fps = 24
        scene.render.fps_base = 1
        first = 1
        for shot in data["shots"]:
            name = shot["id"]
            scene.timeline_markers.new(name, frame=first)
            first += shot["frames"]
            if bl_info["version"][0] >= 2:
                scene.timeline_markers.new(name + ".OUT", frame=first - 1)
        scene.frame_end = first - 1
        context.window.scene = scene
        return {"FINISHED"}


def register():
    bpy.utils.register_class(FT_OT_shot_markers)


def unregister():
    bpy.utils.unregister_class(FT_OT_shot_markers)
