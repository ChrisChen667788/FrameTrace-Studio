"""Bind a known cutaway training asset, with the rotor on maintenance stands.

The source is never written here. Geometry, transforms and the timing contract
are checked before any in-memory changes. The shaft is not in the casing.
"""

import hashlib
import math
import sys
from array import array

import bpy
from mathutils import Matrix

_SIGNATURE = "2614ce9ce0b7194f2e6deae530dbc89eb07213f7d1caab3a28ef975fed35ae1f"
_CENTER = (0.0, 3.35, 1.48)
_RPM = 6.0


def _source(scene):
    objects = [o for o in scene.objects if o.type == "MESH"]
    if len(objects) != 21 or any(not o.active_material for o in objects):
        raise ValueError("汽轮机拆检工程的几何分组不匹配")
    groups = {(o.name[:2], o.active_material.name): o for o in objects}
    digest = hashlib.sha256()
    for index in sorted(groups):
        obj = groups[index]
        mesh = obj.data
        if (
            obj.parent
            or obj.modifiers
            or obj.constraints
            or obj.animation_data
            or obj.matrix_world != Matrix.Identity(4)
            or obj.hide_render
            or mesh.shape_keys
        ):
            raise ValueError("汽轮机输入变换或装配状态与绑定条件不符")
        for sequence, prop, kind, count in (
            (mesh.vertices, "co", "f", 3),
            (mesh.loops, "vertex_index", "i", 1),
        ):
            values = array(kind, [0]) * (len(sequence) * count)
            sequence.foreach_get(prop, values)
            if sys.byteorder != "little":
                values.byteswap()
            digest.update(values.tobytes())
    if digest.hexdigest() != _SIGNATURE:
        raise ValueError("汽轮机几何指纹不匹配，拒绝套用演示轴线")
    return groups


def _solid(collection, name, position, ring, height, material, bevel):
    """Small, editable display hardware with a chamfered silhouette."""
    n = len(ring)
    vertices = [(x, y, h) for h in (-height / 2, height / 2) for x, y in ring]
    faces = [tuple(reversed(range(n))), tuple(range(n, n * 2))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, j + n, i + n))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.materials.append(material)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj.location = position
    edge = obj.modifiers.new("Edge break", "BEVEL")
    edge.width = bevel
    edge.segments = 3
    obj["illustrative"] = True
    return obj


def _support(scene, groups):
    # Original post tips occupy the shaft-end flange swept volume. Move
    # the four removable posts inward along their unchanged foundations.
    posts = groups["05", "gold"]
    posts.data = posts.data.copy()
    for vertex in posts.data.vertices:
        vertex.co.x -= math.copysign(0.25, vertex.co.x)
    posts.data.update()
    posts["display_offset_inward"] = 0.25
    hardware = bpy.data.collections.new("FT • Maintenance details (illustrative)")
    scene.collection.children.link(hardware)
    bronze = groups["02", "bronze"].active_material
    steel = groups["04", "steel"].active_material
    dark = groups["04", "dark"].active_material
    for end in (-1, 1):
        for side in (-1, 1):
            angle = side * math.atan2(0.13, 0.22)
            # Twin stationary bearing pads. Journal radius is 0.21.
            radius = 0.2105 + 0.032
            pad = _solid(
                hardware,
                "FT • Journal shoe",
                (
                    end * 2.37,
                    3.35 + math.sin(angle) * radius,
                    1.48 - math.cos(angle) * radius,
                ),
                [(-0.108, -0.08), (0.108, -0.08), (0.108, 0.08), (-0.108, 0.08)],
                0.064,
                bronze,
                0.005,
            )
            pad.rotation_euler.x = angle
            for offset in (-0.3, 0.3):
                x, y = 2.62 * end + offset, 3.35 + side * 0.393
                z = 0.18
                for name, n, r, h, material in (
                    ("Washer", 36, 0.052, 0.012, steel),
                    ("Nut", 6, 0.039, 0.032, dark),
                    ("Stud", 24, 0.021, 0.012, steel),
                ):
                    ring = [
                        (r * math.cos(i * math.tau / n), r * math.sin(i * math.tau / n))
                        for i in range(n)
                    ]
                    _solid(
                        hardware,
                        "FT • " + name,
                        (x, y, z + h / 2),
                        ring,
                        h,
                        material,
                        0.002,
                    )
                    z += h


def setup(scene, frames, fps):
    """Turn on a local X axis, preserving the original pose at frame one."""
    if type(frames) is not int or frames < 2 or type(fps) is not int or fps < 24:
        raise ValueError("汽轮机示教需至少两帧和 24 fps")
    groups = _source(scene)
    for obj in scene.objects:
        if obj.type in ("CAMERA", "LIGHT") or (
            obj.type == "MESH" and obj.dimensions.x > 200
        ):
            obj.hide_render = True
            obj.hide_viewport = True
    _support(scene, groups)
    rotor = bpy.data.objects.new("FT • Turbine shaft", None)
    scene.collection.objects.link(rotor)
    rotor.empty_display_type = "ARROWS"
    rotor.empty_display_size = 0.25
    rotor.location = _CENTER
    rotor.rotation_mode = "XYZ"
    rotor["demo_rpm"] = _RPM
    parts = [groups["04", name] for name in ("steel", "dark", "blade")]
    for part in parts:
        part.parent = rotor
        part.matrix_parent_inverse = Matrix.Translation(tuple(-x for x in _CENTER))
    for frame in (1, frames):
        rotor.rotation_euler.x = math.tau * (_RPM / 60) * ((frame - 1) / fps)
        rotor.keyframe_insert(data_path="rotation_euler", index=0, frame=frame)
    anim = rotor.animation_data
    channels = anim.action.layers[0].strips[0].channelbag(anim.action_slot)
    for curve in channels.fcurves:
        for k in curve.keyframe_points:
            k.interpolation = "LINEAR"
        curve.update()
    scene.frame_set(1)
    return {
        "rotors": [
            {
                "name": rotor.name,
                "axis": "X",
                "rpm": _RPM,
                "parts": [p.name for p in parts],
            }
        ],
        "fixed": [
            groups[p].name
            for p in (
                ("01", "cast"),
                ("02", "bronze"),
                ("03", "foot"),
                ("05", "gold"),
                ("05", "dark"),
            )
        ],
        "mode": "maintenance_display",
        "notes": "转子已移出汽缸，在检修架上作教学慢转。展示支柱沿轴向内移 0.25 场景单位，增设衬垫和固定件。无机组运行或制造参数。",
    }
