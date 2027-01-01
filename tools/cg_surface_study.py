"""Blender 5.3: create a separate, discrete 24 Hz free-surface study with no handlers."""

import hashlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector


def require(ok):
    if not ok:
        raise ValueError("Invalid mesh, timing or readback")


def sha(path):
    require(path.resolve(strict=True) == path and path.is_file())
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def arrays(folder, row):
    name = f"fluid-{row['index']:03}.npz"
    require(row["file"] == name and sha(folder / name) == row["sha256"])
    with np.load(folder / name, allow_pickle=False) as z:
        xyz = np.ascontiguousarray(z["vertices"][:, (2, 0, 1)], dtype=np.float32)
        faces = np.ascontiguousarray(z["faces"], dtype=np.int32)
    require(
        xyz.shape == (row["vertices"], 3)
        and faces.shape == (row["triangles"], 3)
        and np.isfinite(xyz).all()
        and 0 <= faces.min()
        and faces.max() < len(xyz)
    )
    return xyz, faces


def build(folder, manifest):
    scene = bpy.context.scene
    scene.name = "Fluid support · SI · discrete samples"
    rows = manifest["records"]
    scene.frame_start, scene.frame_end = 1, len(rows)
    scene.render.fps = 24
    scene.render.fps_base = 1
    scene.render.use_motion_blur = False
    scene["ft_source"] = manifest["source"]
    scene["ft_calibrated"] = False
    mat = bpy.data.materials.new("Slurry · diagnostic surface")
    mat.diffuse_color = (0.09, 0.37, 0.46, 1)
    mat.roughness = 0.31
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = mat.diffuse_color
    bsdf.inputs["Roughness"].default_value = 0.31
    for frame, row in enumerate(rows, 1):
        require(row["index"] == frame - 1 and abs(row["t"] - (frame - 1) / 24) < 1e-7)
        v, f = arrays(folder, row)
        mesh = bpy.data.meshes.new(f"Surface {frame:03}")
        mesh.vertices.add(len(v))
        mesh.vertices.foreach_set("co", v.ravel())
        mesh.loops.add(f.size)
        mesh.loops.foreach_set("vertex_index", f.ravel())
        mesh.polygons.add(len(f))
        mesh.polygons.foreach_set("loop_start", np.arange(0, f.size, 3, dtype=np.int32))
        mesh.update(calc_edges=True)
        require(not mesh.validate())
        obj = bpy.data.objects.new(mesh.name, mesh)
        scene.collection.objects.link(obj)
        obj["ft_frame"] = frame
        obj["ft_npz"] = row["sha256"]
        obj["ft_m3"] = row["volume_m3"]
        obj["ft_relative_to_nominal"] = row["difference_nominal"]
        obj.data.materials.append(mat)
        for key, hidden in [(frame - 1, True), (frame, False), (frame + 1, True)]:
            for channel in ("hide_viewport", "hide_render"):
                setattr(obj, channel, hidden)
                obj.keyframe_insert(data_path=channel, frame=key)
    target = Vector((0.0, 0.0, -0.25))
    camera = bpy.data.cameras.new("Oblique")
    obj = bpy.data.objects.new("Oblique", camera)
    scene.collection.objects.link(obj)
    obj.location = (3.4, -2.6, 1.65)
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()
    camera.type = "ORTHO"
    camera.ortho_scale = 3.8
    scene.camera = obj
    for i, (pos, watts, tint) in enumerate(
        [((1, -1, 3), 140, (1, 0.82, 0.62)), ((-2, 2, 1.5), 190, (0.55, 0.84, 1))]
    ):
        lamp = bpy.data.lights.new(f"Softbox {i}", "AREA")
        lamp.energy = watts
        lamp.color = tint
        lamp.size = 2
        o = bpy.data.objects.new(lamp.name, lamp)
        scene.collection.objects.link(o)
        o.location = pos
        o.rotation_euler = (target - o.location).to_track_quat("-Z", "Y").to_euler()
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                space = area.spaces.active
                space.clip_start = 0.01
                space.region_3d.view_location = target
                space.region_3d.view_distance = 3.3
                space.region_3d.view_rotation = obj.rotation_euler.to_quaternion()
                space.shading.color_type = "MATERIAL"
                space.overlay.show_overlays = False
    scene.frame_set(min(11, len(rows)))


def verify(folder, manifest):
    scene = bpy.context.scene
    meshes = [o for o in scene.objects if o.type == "MESH"]
    rows = manifest["records"]
    require(
        scene["ft_source"] == manifest["source"]
        and len(meshes) == len(rows) == scene.frame_end
        and scene.frame_start == 1
        and scene.render.fps == 24
        and scene.render.fps_base == 1
    )
    for frame, row in enumerate(rows, 1):
        scene.frame_set(frame)
        visible = [o for o in meshes if not o.hide_viewport]
        require(
            len(visible) == 1 and visible == [o for o in meshes if not o.hide_render]
        )
        o = visible[0]
        require(o["ft_frame"] == frame and o["ft_npz"] == row["sha256"])
        v, f = arrays(folder, row)
        xyz = np.empty_like(v)
        faces = np.empty_like(f)
        o.data.vertices.foreach_get("co", xyz.ravel())
        o.data.loops.foreach_get("vertex_index", faces.ravel())
        require(np.array_equal(xyz, v) and np.array_equal(faces, f))


def main(folder):
    p = folder / "mesh.json"
    original = sha(p)
    manifest = json.loads(p.read_bytes())
    require(
        manifest["schema"] == "ft.phase.mesh.1"
        and manifest["solver_axes"] == "xyz-m"
        and len(manifest["records"]) == 49
    )
    dest = folder / "surface-study.blend"
    report = folder / "study.json"
    require(not any(x.exists() or x.is_symlink() for x in (dest, report)))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    build(folder, manifest)
    require(
        bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True) == {"FINISHED"}
    )
    bpy.ops.wm.open_mainfile(filepath=str(dest), load_ui=False, use_scripts=False)
    verify(folder, manifest)
    require(sha(p) == original)
    with report.open("x") as out:
        json.dump(
            {
                "source": original,
                "file": sha(dest),
                "frames_verified": 49,
                "interpolation": "discrete",
                "signed_off": False,
                "calibrated": False,
            },
            out,
        )


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
