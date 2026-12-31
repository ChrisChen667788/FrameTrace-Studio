"""Blender-only teaching section for the two-part wet mill demonstration."""

import math
import random
from collections import defaultdict

import bmesh
import bpy
from mathutils import Vector

from frametrace.mill_charge import (
    AXIS_Z,
    BED,
    LINER_RADIUS,
    SLOPE,
    SLURRY_RADIUS,
    charge,
    intercept,
    surface_level,
)
from tools.blender_scene_worker import rgb, surf

CUT = 1.4
TILT = 0.62


def _caps(c):
    # Close the world-space cut with contrasting section faces.
    norm = math.hypot(1, TILT)
    angle = math.atan(TILT)

    def border(x, r, side):
        a = angle + side * math.acos(CUT / (norm * r))
        return (x, r * math.cos(a), AXIS_Z + r * math.sin(a))

    cap, _ = surf("FT • Section face", "#BF8647", 0.56, 0.33)
    for side in [-1, 1]:
        pts = [
            border(x, r, side)
            for x, r in [
                (-2.755, 2.285),
                (2.755, 2.285),
                (2.755, 2.072),
                (-2.755, 2.072),
            ]
        ]
        ob = _mesh(c, "FT • Cut lip", pts, [(0, 1, 2, 3)])
        ob.data.materials.append(cap)
        pts = []
        faces = []
        for i in range(81):
            for r in (2.285, 2.072):
                pts.append(border(side * 2.755, r, (i - 40) / 40))
            if i:
                faces.append((2 * i - 2, 2 * i - 1, 2 * i + 1, 2 * i))
        ob = _mesh(c, "FT • Section arc", pts, faces)
        ob.data.materials.append(cap)


def _object(collection, name, data):
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    return obj


def _mesh(c, name, points, faces=()):
    data = bpy.data.meshes.new(name)
    data.from_pydata(points, (), faces)
    data.update()
    return _object(c, name, data)


def _opening(mat):
    # The opening is fixed in world space while the casing continues to turn.
    new = mat.copy()
    new.name = "FT window • " + mat.name
    nodes = new.node_tree.nodes
    link = new.node_tree.links.new
    out = next(n for n in nodes if n.type == "OUTPUT_MATERIAL" and n.is_active_output)

    def node(t, x, y):
        n = nodes.new("ShaderNode" + t)
        n.location = (x, y)
        return n

    pos = node("NewGeometry", -960, 760).outputs["Position"]
    sep = node("SeparateXYZ", -730, 760)
    link(pos, sep.inputs[0])

    def op(name, a, b, x, y):
        n = node("Math", x, y)
        n.operation = name
        link(a, n.inputs[0])
        if isinstance(b, (int, float)):
            n.inputs[1].default_value = b
        else:
            link(b, n.inputs[1])
        return n.outputs[0]

    ax = op("ABSOLUTE", sep.outputs["X"], 0, -530, 920)
    width = op("LESS_THAN", ax, 2.755, -320, 920)
    z = op("MULTIPLY", sep.outputs["Z"], TILT, -530, 520)
    h = op("ADD", sep.outputs["Y"], z, -320, 520)
    near = op("GREATER_THAN", h, TILT * AXIS_Z + CUT, -140, 520)
    mask = op("MULTIPLY", near, width, 40, 750)
    tr = node("BsdfTransparent", 80, 350)
    mix = node("MixShader", 320, 400)
    link(mask, mix.inputs[0])
    link(out.inputs["Surface"].links[0].from_socket, mix.inputs[1])
    link(tr.outputs[0], mix.inputs[2])
    link(mix.outputs[0], out.inputs["Surface"])
    return new


def _section(scene):
    mats = {}
    moving = scene.objects["Mill.Drum"]
    occluded = next(c for c in scene.collection.children if c.name.startswith("09 "))
    if len(occluded.objects) != 4 or len(moving.children) != 329:
        raise ValueError("球床或旋转装配与当前教学模型不符")
    for obj in occluded.objects:
        obj.hide_render = True
        obj.hide_set(True)
    for obj in moving.children:
        if obj.name.startswith(("筒壁", "中段法兰", "拼接法兰")):
            if obj.name.startswith("拼接法兰") and abs(obj.location.x) > 2.8:
                continue
            obj.hide_render = True
            obj.hide_set(True)
            continue
        if not obj.name.startswith(("筒体名义外包络", "筒衬")):
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if not mat:
                continue
            if mat not in mats:
                mats[mat] = _opening(mat)
            slot.link = "OBJECT"
            slot.material = mats[mat]
    return len(mats)


def _animate(obj, sample, stride):
    obj.shape_key_add(name="Basis")
    points = sorted(set(range(1, 97, stride)) | {96})
    for i, frame in enumerate(points):
        key = obj.shape_key_add(name=f"Time {frame:03d}", from_mix=False)
        key.data.foreach_set(
            "co", [v for point in sample((frame - 1) / 24) for v in point]
        )
        for j in range(max(0, i - 1), min(i + 2, len(points))):
            key.value = 1 if i == j else 0
            key.keyframe_insert("value", frame=points[j])
    for layer in obj.data.shape_keys.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for curve in bag.fcurves:
                    for key in curve.keyframe_points:
                        key.interpolation = "LINEAR"


def _surface(c):
    nx, ny = 84, 50
    a, b = intercept(SLURRY_RADIUS, BED - 0.023)
    samples = [
        (-2.87 + 5.74 * i / nx, a + (b - a) * j / ny)
        for j in range(ny + 1)
        for i in range(nx + 1)
    ]

    def points(t):
        return [(x, y, AXIS_Z + surface_level(x, y, t)) for x, y in samples]

    faces = []
    for j in range(ny):
        for i in range(nx):
            n = j * (nx + 1) + i
            faces.append((n, n + 1, n + nx + 2, n + nx + 1))
    liquid = _mesh(c, "FT • Wet pulp", points(0), faces)
    for f in liquid.data.polygons:
        f.use_smooth = True
    mat, shader = surf("FT • Silt", "#4F443A", 0.045, 0.24)
    shader.inputs["Coat Weight"].default_value = 0.38
    shader.inputs["Coat Roughness"].default_value = 0.14
    nodes = mat.node_tree.nodes
    link = mat.node_tree.links.new
    noise = nodes.new("ShaderNodeTexNoise")
    noise.location = (-620, 40)
    noise.inputs["Scale"].default_value = 79
    noise.inputs["Detail"].default_value = 3
    bump = nodes.new("ShaderNodeBump")
    bump.location = (-340, 20)
    bump.inputs["Strength"].default_value = 0.36
    bump.inputs["Distance"].default_value = 0.014
    link(noise.outputs["Fac"], bump.inputs["Height"])
    link(bump.outputs[0], shader.inputs["Normal"])
    liquid.data.materials.append(mat)
    # Continue the liquid under the free surface to the liner.
    start = math.atan2(BED - 0.023 + SLOPE * a, a)
    stop = math.atan2(BED - 0.023 + SLOPE * b, b)
    bottom = []
    underside = []
    for i in range(81):
        angle = start + (stop - start) * i / 80
        for x in (-2.87, 2.87):
            bottom.append(
                (
                    x,
                    SLURRY_RADIUS * math.cos(angle),
                    AXIS_Z + SLURRY_RADIUS * math.sin(angle),
                )
            )
        if i:
            underside.append((2 * i - 2, 2 * i, 2 * i + 1, 2 * i - 1))
    underside.extend([tuple(range(0, 162, 2)), tuple(range(161, 0, -2))])
    body = _mesh(c, "FT • Pulp boundary", bottom, underside)
    body.data.materials.append(mat)
    _animate(liquid, points, 4)
    return len(samples)


def _profiles(rpm):
    profiles = defaultdict(list)
    for x, path, start, d, kind in charge(rpm):
        profiles[(kind, d)].append((x, path, start))
    return profiles


def _center(x, path, start, t):
    y, z = path.yz(start + t)
    return (
        x + 0.003 * math.sin(5 * (start + t)) + 0.028 * math.sin(5.2 * y + 2.2 * t),
        y,
        z + AXIS_Z,
    )


def _particles(c, rpm):
    profiles = _profiles(rpm)
    rnd = random.Random(23)
    mats = {}
    for kind, color in zip(
        ("media", "ore0", "ore1", "ore2", "ore3"),
        ("#A4B0B9", "#7A503A", "#474241", "#876B57", "#AEA499"),
        strict=True,
    ):
        steel = kind == "media"
        mat, shader = surf(
            "FT • " + kind, color, 0.89 if steel else 0.02, 0.19 if steel else 0.34
        )
        shader.inputs["Coat Weight"].default_value = 0.21
        mats[kind] = mat
    for (kind, d), paths in profiles.items():
        name = f"FT • {kind} {int(d * 1000)}"

        def sample(t, paths=paths):
            return [_center(x, path, start, t) for x, path, start in paths]

        cloud = _mesh(c, name, sample(0))
        _animate(cloud, sample, 1)
        cloud.instance_type = "VERTS"
        cloud.show_instancer_for_render = False
        cloud.show_instancer_for_viewport = False
        steel = kind == "media"
        m = bmesh.new()
        bmesh.ops.create_icosphere(m, subdivisions=3 if steel else 2, radius=d * 0.5)
        if not steel:
            for v in m.verts:
                v.co *= rnd.uniform(0.58, 1.0)
        for face in m.faces:
            face.smooth = steel
        proto = bpy.data.meshes.new(name + " source")
        m.to_mesh(proto)
        m.free()
        proto.materials.append(mats[kind])
        exemplar = _object(c, name + " instance", proto)
        exemplar.parent = cloud
        for f in (1, 96):
            exemplar.rotation_euler.x = rnd.uniform(0, 6) + (f - 1) / 24 * 5.5
            exemplar.keyframe_insert("rotation_euler", frame=f)
    balls = sum(len(ps) for (kind, _), ps in profiles.items() if kind == "media")
    return balls, sum(map(len, profiles.values())) - balls


def _lighting(c):
    for n, xyz, power, width, height, color in (
        ("FT • Section softbox", (-0.3, 1.32, 5.2), 180, 4, 0.53, "#FFE6C5"),
        ("FT • Ore edge", (0, -1.45, 3.79), 95, 4.3, 0.33, "#B2E2FF"),
    ):
        light = bpy.data.lights.new(n, "AREA")
        light.shape = "RECTANGLE"
        light.size = width
        light.size_y = height
        light.energy = power
        light.color = rgb(color)[:3]
        obj = _object(c, n, light)
        obj.location = xyz
        obj.rotation_euler = (
            (Vector((0, 0, 2.8)) - obj.location).to_track_quat("-Z", "Y").to_euler()
        )


def _camera(scene, c):
    data = bpy.data.cameras.new("FT • Charge")
    data.dof.use_dof = True
    data.dof.aperture_fstop = 5.6
    data.clip_start = 0.025
    obj = _object(c, "FT • Charge", data)
    obj.rotation_mode = "QUATERNION"
    scene.camera = obj
    for f in range(1, 97):
        t = (f - 1) / 95
        t = t * t * (3 - 2 * t)
        obj.location = (2.5 - 3.42 * t, 7.88 - 4.72 * t, 8.7 - 3.6 * t)
        target = Vector((-0.04, 0.12 + 0.53 * t, 3.08 - 0.245 * t))
        aim = target - obj.location
        obj.rotation_quaternion = aim.to_track_quat("-Z", "Y")
        data.lens = 38 + 14 * t
        data.dof.focus_distance = aim.length
        obj.keyframe_insert("location", frame=f)
        obj.keyframe_insert("rotation_quaternion", frame=f)
        data.keyframe_insert("lens", frame=f)
        data.dof.keyframe_insert("focus_distance", frame=f)


def setup(scene):
    if (
        scene.render.fps != 24
        or scene.frame_start != 1
        or scene.frame_end != 96
        or scene.render.fps_base != 1
    ):
        raise ValueError("需要 96 帧、24 fps 的教学工程")
    scene.frame_set(1)
    count = _section(scene)
    group = bpy.data.collections.new("FT • Wet grinding")
    scene.collection.children.link(group)
    rpm = scene.objects["Mill.Drum"]["teaching_rpm"]
    balls, rocks = _particles(group, rpm)
    samples = _surface(group)
    _caps(group)
    _lighting(group)
    _camera(scene, group)
    scene.frame_set(1)
    return {
        "type": "wet_grinding",
        "axis": "X",
        "axis_height": AXIS_Z,
        "drum_rpm": rpm,
        "cutaway_materials": count,
        "balls": balls,
        "ore": rocks,
        "diameters_mm": [50, 60, 80],
        "surface_points": samples,
        "scope": "湿磨教学剖面。按筒体角速度提升，假定脱离速度后按重力下落，沿预设分层轨道回流。矿浆为有界波面，不含碰撞、破碎、流体解算或实测工况。",
    }


def verify(scene):
    """Read back the animated particle centres and a witness on the wet surface."""
    if (
        scene.frame_start,
        scene.frame_end,
        scene.render.fps,
        scene.render.fps_base,
    ) != (1, 96, 24, 1):
        raise ValueError("湿磨教学工程时基不一致")
    profiles = _profiles(scene.objects["Mill.Drum"]["teaching_rpm"])
    groups = []
    for (kind, d), paths in profiles.items():
        obj = scene.objects[f"FT • {kind} {int(d * 1000)}"]
        if (
            obj.hide_render
            or obj.instance_type != "VERTS"
            or len(obj.children) != 1
            or obj.children[0].hide_render
            or obj.children[0].type != "MESH"
        ):
            raise ValueError("湿磨粒子实例信息已变更")
        groups.append((obj, d / 2, paths))
    surface = scene.objects["FT • Wet pulp"]
    if surface.hide_render or len(surface.data.vertices) != 4335:
        raise ValueError("液面几何数据不符")
    frame = scene.frame_current
    sub = scene.frame_subframe
    worst = 0.0
    margin = math.inf
    samples = 0
    wave = []
    try:
        for i in range(1, 97):
            scene.frame_set(i)
            t = (i - 1) / 24
            graph = bpy.context.evaluated_depsgraph_get()
            wet = surface.evaluated_get(graph)
            wave.append((wet.matrix_world @ wet.data.vertices[2167].co).z)
            for obj, radius, paths in groups:
                eval_obj = obj.evaluated_get(graph)
                mat = eval_obj.matrix_world
                for vertex, track in zip(eval_obj.data.vertices, paths, strict=True):
                    actual = mat @ vertex.co
                    err = math.dist(actual, _center(*track, t))
                    if not err < 1e-5:
                        raise ValueError(f"第 {i} 帧湿磨轨迹发生偏移")
                    worst = max(worst, err)
                    margin = min(
                        margin,
                        LINER_RADIUS - math.hypot(actual.y, actual.z - AXIS_Z) - radius,
                    )
                    samples += 1
        swing = max(wave) - min(wave)
        if margin <= 0 or not all(map(math.isfinite, wave)) or swing < 0.025:
            raise ValueError("湿磨颗粒越界或液面停滞")
    finally:
        scene.frame_set(frame, subframe=sub)
    return {
        "clouds": len(groups),
        "particle_samples": samples,
        "max_center_delta": worst,
        "min_nominal_liner_margin": margin,
        "wave_center_range": swing,
    }
