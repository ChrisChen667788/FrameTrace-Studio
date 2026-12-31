"""Rigid motion for the numbered, two-piece shell mill teaching assembly.

Runs inside Blender on a trusted working copy. The gear ratio comes from the
model's teeth. The playback speed and sign are demonstration choices only.
"""

from math import atan2, dist, hypot, isfinite, tau

import bpy
from mathutils import Matrix

DRUM_RPM = 3.5
RING = "大齿圈 · 参考齿形"
PINION = "小齿轮 · 双支承"
FIXED = (
    "主轴承下座",
    "中空轴承合盖",
    "剖分轴承壳",
    "浅黄色联轴器防护罩",
    "同步电机 · 箱形定子外壳",
    "大齿罩折面侧颊",
    "筛上物短导槽",
    "筛口下缘磨带",
)


def _require(value):
    if not value:
        raise ValueError(
            "球磨装配结构、坐标或绑定状态不匹配，请使用未绑定的原始装配副本"
        )


def _teeth(obj):
    """Each gear in this assembly has two tip corners per tooth on each face."""
    points = [obj.matrix_world @ v.co - obj.location for v in obj.data.vertices]
    radii = [hypot(v.y, v.z) for v in points]
    peak = max(radii)
    tips = {
        round(atan2(v.z, v.y), 6)
        for v, r in zip(points, radii, strict=True)
        if peak - r < 0.0003
    }
    _require(len(tips) % 2 == 0)
    return len(tips) // 2


def _parts(scene):
    # The section-view collection overlaps the shell collections. Bind by
    # primary assembly groups, never by iterating all users of each mesh.
    def group(prefix, count):
        matches = [
            c for c in scene.collection.children if c.name.startswith(prefix + " ")
        ]
        _require(len(matches) == 1 and len(matches[0].objects) == count)
        return list(matches[0].objects)

    _require(scene.unit_settings.scale_length == 1.0)
    drum = group("01", 33) + group("02", 124) + group("08", 153)
    gears = group("04", 7)
    pinion = [o for o in gears if o.name == PINION]
    drum.extend(o for o in gears if o.name != PINION)
    drum.extend(
        o
        for o in group("12b", 53)
        if o.name.startswith(
            (
                "筒筛入口锥接段",
                "筒筛横向环肋",
                "外筒筛条",
                "动态筛口外缘",
                "内圈受磨前唇",
            )
        )
    )
    pinion.extend(
        o
        for o in group("07b", 41)
        if o.name.startswith(("联轴器半体", "小齿轮轴", "主电机轴"))
    )
    pinion.extend(
        o for o in group("07", 230) if o.name in ("外轴端加工凸台", "裸轴末端小径")
    )
    _require(len(drum) == 329 and len(pinion) == 7)
    moving = drum + pinion
    _require(len(set(moving)) == len(moving))
    for o in moving:
        _require(
            o.type == "MESH"
            and not o.parent
            and not o.animation_data
            and not o.constraints
        )
    for name in FIXED:
        o = scene.objects.get(name)
        _require(
            o is not None
            and o.type == "MESH"
            and o not in moving
            and not o.parent
            and not o.animation_data
        )
    ring = scene.objects.get(RING)
    gear = scene.objects.get(PINION)
    _require(ring in drum and gear in pinion)
    for o, location, n in [
        (ring, (3.14, 0, 3.35), 11152),
        (gear, (3.34, 3.370421, 2.57), 1748),
    ]:
        _require(dist(o.location, location) < 1e-5 and len(o.data.vertices) == n)
        _require(
            dist(o.scale, (1, 1, 1)) < 1e-6 and dist(o.rotation_euler, (0, 0, 0)) < 1e-6
        )
    for o in pinion:
        _require(dist(o.location[1:], gear.location[1:]) < 1e-5)
    shell = [o for o in drum if o.name.startswith("筒体名义外包络")]
    _require(
        len(shell) == 2
        and all(
            dist(o.location, (0, 0, 3.35)) < 1e-5 and len(o.data.vertices) == 1412
            for o in shell
        )
    )
    counts = (_teeth(ring), _teeth(gear))
    _require(counts == (164, 23))
    return drum, pinion, tuple(shell[0].location), tuple(gear.location), counts


def _rotor(scene, name, pivot, parts, rpm, frames, fps):
    rig = bpy.data.objects.new(name, None)
    rig.empty_display_type = "ARROWS"
    rig.empty_display_size = 0.45
    rig.location = pivot
    rig["teaching_rpm"] = rpm
    scene.collection.objects.link(rig)
    inverse = Matrix.Translation(pivot).inverted()
    for obj in parts:
        obj.parent = rig
        obj.matrix_parent_inverse = inverse
    for frame in [1, frames]:
        rig.rotation_euler.x = tau * rpm * (frame - 1) / (60 * fps)
        rig.keyframe_insert(data_path="rotation_euler", index=0, frame=frame)
    # Explicit slopes also give correct velocities at subframes.
    for layer in rig.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    for point in curve.keyframe_points:
                        point.interpolation = "LINEAR"
    return {"name": rig.name, "axis": "X", "rpm": rpm, "parts": [o.name for o in parts]}


def setup(scene, frames, fps):
    """Bind the rotating shell, liners, trommel, pinion and coaxial shafts."""
    if (
        type(frames) is not int
        or frames < 2
        or type(fps) not in (int, float)
        or not isfinite(fps)
        or fps <= 0
    ):
        raise ValueError("帧数与帧率不合法")
    drum, pinion, center, shaft, (large, small) = _parts(scene)
    rate = min(DRUM_RPM, 0.40 * fps * 60 / large)
    rotors = [
        _rotor(scene, "Mill.Drum", center, drum, rate, frames, fps),
        _rotor(scene, "Mill.Drive", shaft, pinion, -rate * large / small, frames, fps),
    ]
    scene.frame_set(1)
    return {
        "rotors": rotors,
        "fixed": list(FIXED),
        "gear_teeth": [large, small],
        "scope": "齿数按模型计数，转速与方向为降速示教。保留外罩，未模拟磨球碰撞、矿浆或现场工况。",
    }


def study_view(scene):
    """Virtual opt-in cutaway for the training view only. Keep the full rig."""
    guards = [c for c in scene.collection.children if c.name.startswith("05 ")]
    _require(len(guards) == 1 and len(guards[0].objects) == 92)
    for obj in guards[0].objects:
        obj.hide_render = True
        obj.hide_set(True)
    return {
        "scope": "独立虚拟剖示，隐去齿罩及附属件观察模型啮合。无操作指导或实机工况。",
        "virtual_cutaway": True,
        "hidden_meshes": len(guards[0].objects),
    }
