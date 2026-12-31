"""Optional Blender background integration. Run twice, first 'build' then 'verify'.

Start with a trusted local access-controlled .blend, with Python autoexec disabled.
Short removable fixture parts and a second camera are added only to a new file.
"""

import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from mathutils.bvhtree import BVHTree

mode, directory = sys.argv[sys.argv.index("--") + 1 :]
target = Path(directory)
scene = bpy.context.scene
assert bpy.data.objects["FT.Particle"].type == "MESH"
assert scene.camera.name == "FT.Camera"
assert scene.frame_end >= 24
hub = Vector((0.22, 0.14, 0.1))
length = 0.060


def new(name, data):
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return obj


def solid(name, dims):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    bmesh.ops.scale(bm, vec=dims, verts=bm.verts[:])
    bm.to_mesh(mesh)
    bm.free()
    return new(name, mesh)


def build():
    joint = new("Pilot.hinge", None)
    joint.location = hub
    bar = solid("Pilot.bar", (length, 0.012, 0.010))
    bar.location = (length / 2, 0, 0)
    bar.parent = joint
    material = bpy.data.materials.new("Pilot.alloy")
    material.diffuse_color = (0.1, 0.32, 0.65, 1)
    bar.data.materials.append(material)
    stop = solid("Pilot.stop", (0.006, 0.006, 0.006))
    stop.location = hub + Vector((0.059, 0, 0))
    camera = new("Pilot.camera", bpy.data.cameras.new("Pilot.camera"))
    camera.data.lens = 48
    camera.data.clip_start = 0.001
    camera.location = hub + Vector((0.01, -0.16, 0.26))
    camera.rotation_euler = (
        (hub + Vector((0.03, 0, 0)) - camera.location)
        .to_track_quat("-Z", "Y")
        .to_euler()
    )
    light = new("Pilot.light", bpy.data.lights.new("Pilot.light", "AREA"))
    light.location = hub + Vector((0, 0, 0.15))
    light.data.energy = 3
    for frame in range(25):
        joint.rotation_euler.z = math.radians((frame - 12) * 5)
        joint.keyframe_insert(data_path="rotation_euler", frame=frame)
    dest = target / "hinge.blend"
    assert Path(bpy.data.filepath) != dest
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), copy=True)


def mesh(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.transform(obj.matrix_world)
    return bm


def measure():
    camera = bpy.data.objects["Pilot.camera"]
    stop = bpy.data.objects["Pilot.stop"]
    bar = bpy.data.objects["Pilot.bar"]
    lamp = bpy.data.objects["Pilot.light"]
    assert (
        bar.parent.animation_data.action and bar.data.materials[0].name == "Pilot.alloy"
    )
    assert lamp.data.energy == 3 and camera.data.lens == 48
    output = []
    contacts = []
    truth = []
    for i in range(25):
        scene.frame_set(i)
        angle = math.radians((i - 12) * 5)
        expected = hub + Vector(
            (length * math.cos(angle), length * math.sin(angle), 0.005)
        )
        actual = bar.matrix_world @ Vector((length / 2, 0, 0.005))
        error = (expected - actual).length * 1000
        assert error < 0.001, (
            i,
            tuple(expected),
            tuple(actual),
            error,
            bar.parent.rotation_euler.z,
        )
        screen = world_to_camera_view(scene, camera, actual)
        assert 0 < screen.x < 1 and 0 < screen.y < 1 and screen.z > 0
        local = camera.matrix_world.inverted() @ expected
        frame = camera.data.view_frame(scene=scene)
        x = local.x * frame[0].z / local.z
        y = local.y * frame[0].z / local.z

        def scale(v, axis, frame=frame):
            edges = [point[axis] for point in frame]
            return (v - min(edges)) / (max(edges) - min(edges))

        px = math.hypot(
            (scale(x, 0) - screen.x) * scene.render.resolution_x,
            (scale(y, 1) - screen.y) * scene.render.resolution_y,
        )
        assert px < 0.01
        a = mesh(bar)
        b = mesh(stop)
        contact = bool(BVHTree.FromBMesh(a).overlap(BVHTree.FromBMesh(b)))
        if contact:
            contacts.append(i)
        # Separating axes for two oriented rectangles, independent of Blender BVH.
        intersects = True
        for axis in (angle, angle + math.pi / 2, 0, math.pi / 2):
            center = 0.059 * math.cos(axis) - 0.03 * math.cos(axis - angle)
            extent = (
                0.03 * abs(math.cos(axis - angle))
                + 0.006 * abs(math.sin(axis - angle))
                + 0.003 * (abs(math.cos(axis)) + abs(math.sin(axis)))
            )
            if abs(center) > extent:
                intersects = False
        if intersects:
            truth.append(i)
        sliced = bmesh.ops.bisect_plane(
            a,
            geom=a.verts[:] + a.edges[:] + a.faces[:],
            plane_co=hub,
            plane_no=(0, 0, 1),
            dist=1e-8,
        )
        vertices = [
            p.co for p in sliced["geom_cut"] if isinstance(p, bmesh.types.BMVert)
        ]
        assert len(vertices) == 4
        width = (
            max(
                (v - hub).dot(Vector((-math.sin(angle), math.cos(angle), 0)))
                for v in vertices
            )
            - min(
                (v - hub).dot(Vector((-math.sin(angle), math.cos(angle), 0)))
                for v in vertices
            )
        ) * 1000
        assert abs(width - 12) < 0.001
        output.append(
            {
                "frame": i,
                "error_mm": error,
                "error_px": px,
                "section_width_mm": width,
                "contact": contact,
                "point": list(actual),
                "camera": list(camera.matrix_world.translation),
                "original_camera": list(scene.camera.matrix_world.translation),
            }
        )
        a.free()
        b.free()
    assert truth == contacts and 0 < len(contacts) < 25
    return {
        "samples": output,
        "contact_frames": contacts,
        "analytic": truth,
        "version": bpy.app.version_string,
        "max_mm": max(r["error_mm"] for r in output),
        "max_px": max(r["error_px"] for r in output),
        "cameras": [scene.camera.name, camera.name],
        "material": list(bar.data.materials[0].diffuse_color),
        "lamp": lamp.name,
    }


if mode == "build":
    build()
else:
    assert mode == "verify"
record = measure()
if mode == "verify":
    assert record == json.loads((target / "build.json").read_text())
(target / f"{mode}.json").write_text(json.dumps(record, indent=2))
print("REOPEN", mode, record["max_mm"], record["max_px"], record["contact_frames"])
