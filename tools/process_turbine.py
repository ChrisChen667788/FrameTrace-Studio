"""Create an independent three-stage sectional teaching model in the workshop.

Steam is encoded by projected energy trails, not by smoke or a CFD solution.
The detached rotor and maintenance hardware never appear in this shot.
"""

from math import cos, pi, sin, tau

import bpy
from mathutils import Vector

from frametrace.steam_stage import RPM, STAGES, expansion, path, tip, transit

CENTER = Vector((0, 1.65, 2.1))
PREFIX = "FT • Steam section"
START = -2.97
END = 1.68


def _mesh(group, name, vertices, faces, material, rotor=None, edge=0, smooth=False):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.materials.append(material)
    data.update()
    obj = bpy.data.objects.new(name, data)
    group.objects.link(obj)
    if rotor is not None:
        obj.parent = rotor
    else:
        obj.location = CENTER
    if smooth:
        for p in data.polygons:
            p.use_smooth = True
    if edge:
        b = obj.modifiers.new("Edge break", "BEVEL")
        b.width = edge
        b.segments = 3
        b.harden_normals = True
        obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return obj


def _rings(
    group,
    name,
    profile,
    material,
    rotor=None,
    edge=0.009,
    section=False,
    sides=128,
    offset=(0, 0),
):
    """Surface of revolution around X; profile goes along +X on the outside."""
    a, b = (START, END) if section else (0, tau)
    points = []
    faces = []
    count = len(profile)
    for i in range(sides + int(section)):
        theta = a + (b - a) * i / sides
        points.extend(
            (x, r * cos(theta) + offset[0], r * sin(theta) + offset[1])
            for x, r in profile
        )
    for i in range(sides):
        p = i * count
        q = ((i + 1) % (sides + int(section))) * count
        for j in range(count):
            k = (j + 1) % count
            faces.append((p + j, q + j, q + k, p + k))
    if section:
        faces.append(tuple(range(count)))
        faces.append(tuple(reversed(range(sides * count, (sides + 1) * count))))
    return _mesh(group, name, points, faces, material, rotor, edge=edge)


def _profile(x, w, inner, outer):
    a, b = x - w / 2, x + w / 2
    return [(a, outer), (b, outer), (b, inner), (a, inner)]


def _row(group, moving, stage, mat, rotor):
    """Closed, twisted blades, sharing a mesh per row. Each ring has a hub and tip."""
    x = STAGES[stage] + (0.36 if moving else -0.36)
    shift = 1 if moving else -1
    count = (34 if moving else 27) + 4 * stage
    blade_span = tip(stage)
    r0, r1 = (0.677, blade_span) if moving else (0.715, blade_span + 0.067)
    segments = 12
    levels = 8
    points = []
    faces = []
    total = 0
    for k in range(count):
        angle = tau * k / count
        total += 1
        start = len(points)
        for n in range(levels + 1):
            t = n / levels
            radius = r0 + (r1 - r0) * t
            pitch = shift * (0.13 + 0.11 * t)
            for j in range(segments * 2):
                u = j * pi / segments
                s = (1 - cos(u)) / 2
                along = (s - 0.5) * (0.42 - 0.065 * t)
                arc = shift * 0.078 * (1 - (2 * s - 1) ** 2) + pitch * (s - 0.5)
                thick = (0.038 - 0.016 * t) * sin(u) * (1.28 - 0.55 * s)
                theta = angle + (arc + thick + shift * 0.048 * t) / radius
                points.append(
                    (
                        x + along + 0.042 * t * t,
                        radius * cos(theta),
                        radius * sin(theta),
                    )
                )
        size = 2 * segments
        for n in range(levels):
            for j in range(size):
                a = start + n * size + j
                b = start + n * size + (j + 1) % size
                faces.append((a, b, b + size, a + size))
        faces.append(tuple(reversed(range(start, start + size))))
        faces.append(tuple(range(start + size * levels, start + size * (levels + 1))))
    name = ("Rotor · 动叶" if moving else "Guide · 静叶") + f" {stage + 1:02d}"
    obj = _mesh(group, name, points, faces, mat, rotor if moving else None, smooth=True)
    # Preserve sharp radial blade tips while smoothing the airfoils.
    for face in obj.data.polygons:
        if face.loop_total > 4:
            face.use_smooth = False
    return total


def _chamber(group, rotor):
    materials = bpy.data.materials
    steel = materials["steel"]
    bright = materials["bright"]
    dark = materials["dark"]
    cast = materials["cast"]
    bronze = materials["bronze"]
    blade = materials["blade"]
    flange = materials["flange"]
    _rings(
        group,
        "Main shaft",
        [
            (-3.9, 0.255),
            (-3.18, 0.255),
            (-3.14, 0.32),
            (-2.66, 0.32),
            (-2.48, 0.50),
            (-2.36, 0.66),
            (2.36, 0.66),
            (2.48, 0.5),
            (2.66, 0.32),
            (3.14, 0.32),
            (3.18, 0.255),
            (3.9, 0.255),
            (3.9, 0.045),
            (-3.9, 0.045),
        ],
        steel,
        rotor,
    )

    def block(name, x, z, w, d, h, mat):
        box = [
            (x + a * w / 2, b * d / 2, z + c * h / 2)
            for c in (-1, 1)
            for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1))
        ]
        faces = [(3, 2, 1, 0), (4, 5, 6, 7)]
        for j in range(4):
            n = (j + 1) % 4
            faces.append((j, n, n + 4, j + 4))
        _mesh(group, name, box, faces, mat, edge=0.026)

    block("Foundation", 0, -2.06, 8.8, 5, 0.08, flange)
    for side in (-1, 1):
        x = 3.34 * side
        _rings(group, "Journal housing", _profile(x, 0.28, 0.27, 0.55), cast)
        _rings(group, "Bearing race", _profile(x, 0.30, 0.267, 0.35), bronze)
        block("Bearing plinth", x, -1.14, 0.29, 1.05, 1.76, cast)
        block("Machined support", x, -0.27, 0.29, 1.26, 0.16, flange)
        block("Anchor", x, -1.91, 0.56, 1.6, 0.22, cast)
        y = 1.63 * side
        height = 0.43 - 0.12 * y
        block("Casing support", y, -2.02 + height / 2, 0.68, 1.56, height, cast)
        for pos, w, r, m in (
            (2.82, 0.16, 0.36, dark),
            (3.06, 0.065, 0.35, bright),
            (3.51, 0.05, 0.28, dark),
            (3.78, 0.14, 0.47, steel),
        ):
            _rings(group, "Shaft collar", _profile(side * pos, w, 0.25, r), m, rotor)
        for k in range(12):
            t = tau * k / 12
            _rings(
                group,
                "Drive stud",
                _profile(side * 3.89, 0.08, 0.002, 0.043),
                dark,
                rotor,
                0.003,
                sides=6,
                offset=(0.385 * cos(t), 0.385 * sin(t)),
            )
    rows = []
    for i, x in enumerate(STAGES):
        radius = tip(i)
        # Casing wall, bolted split rings and bronze liner.
        _rings(
            group,
            "Casing • sector",
            [
                (x - 0.75, radius + 0.24),
                (x + 0.75, radius + 0.42),
                (x + 0.75, radius + 0.288),
                (x - 0.75, radius + 0.108),
            ],
            cast,
            section=True,
        )
        _rings(
            group,
            "Runner • inner wall",
            [
                (x - 0.748, radius + 0.109),
                (x + 0.748, radius + 0.288),
                (x + 0.748, radius + 0.241),
                (x - 0.748, radius + 0.064),
            ],
            flange,
            section=True,
        )
        for delta, w in [(-0.68, 0.115), (0.15, 0.065), (0.66, 0.09)]:
            r = radius + 0.33 + 0.12 * delta
            _rings(
                group,
                "Casing rib",
                _profile(x + delta, w, r - 0.014, r + 0.115),
                cast,
                section=True,
            )
        _rings(
            group,
            "Nozzle seat",
            _profile(x - 0.36, 0.49, radius + 0.048, radius + 0.183),
            bronze,
            section=True,
        )
        _rings(
            group,
            "Sealing lip",
            _profile(x - 0.36, 0.47, 0.696, 0.761),
            bronze,
        )
        _rings(group, "Blade roots", _profile(x + 0.36, 0.43, 0.65, 0.71), steel, rotor)
        for dx in (0.138, 0.58):
            _rings(
                group,
                "Rotor groove",
                _profile(x + dx, 0.04, 0.655, 0.681),
                dark,
                rotor,
                0.004,
            )
        rows.append(
            {
                "stator_segments_shown": _row(group, False, i, bronze, rotor),
                "rotor_blades": _row(group, True, i, blade, rotor),
            }
        )
        for end in (-0.724, 0.725):
            r = radius + 0.333 + 0.12 * end
            _rings(
                group,
                "Split joint",
                _profile(x + end, 0.04, r - 0.065, r + 0.128),
                bright,
                section=True,
            )
            for k in range(15):
                a = START + 0.12 + k * (END - START - 0.24) / 14
                off = ((r + 0.076) * cos(a), (r + 0.076) * sin(a))
                _rings(
                    group,
                    "Joint fastener",
                    _profile(x + end * 0.85, 0.061, 0.002, 0.041),
                    dark,
                    edge=0.003,
                    sides=6,
                    offset=off,
                )
    return rows


def _flow_material(strength):
    """World X encodes energy level. The camera sees the trails without casting light."""
    mat = bpy.data.materials.new("Enthalpy • illustrative")
    mat.use_nodes = True
    mat.cycles.emission_sampling = "NONE"
    nodes = mat.node_tree.nodes
    links = mat.node_tree.links
    nodes.clear()

    def node(kind, x):
        v = nodes.new("ShaderNode" + kind)
        v.location = (x, 0)
        return v

    world = node("NewGeometry", -920)
    x = node("SeparateXYZ", -710)
    links.new(world.outputs["Position"], x.inputs[0])
    normalize = node("MapRange", -520)
    normalize.inputs["From Min"].default_value = -2.7
    normalize.inputs["From Max"].default_value = 2.7
    links.new(x.outputs[0], normalize.inputs["Value"])
    ramp = node("ValToRGB", -285)
    links.new(normalize.outputs[0], ramp.inputs[0])
    colors = ramp.color_ramp.elements
    colors[0].color = (1, 0.24, 0.022, 1)
    colors[1].color = (0.02, 0.56, 1, 1)
    colors.new(0.36).color = (1, 0.56, 0.075, 1)
    colors.new(0.58).color = (0.69, 0.97, 1, 1)
    emit = node("Emission", 35)
    emit.inputs["Strength"].default_value = strength
    links.new(ramp.outputs["Color"], emit.inputs["Color"])
    links.new(emit.outputs[0], node("OutputMaterial", 270).inputs["Surface"])
    return mat


def _trace(group, name, coords, radius, mat):
    d = bpy.data.curves.new(name, "CURVE")
    d.dimensions = "3D"
    d.resolution_u = 1
    d.bevel_depth = radius
    d.bevel_resolution = 1
    spline = d.splines.new("POLY")
    spline.points.add(len(coords) - 1)
    for p, co in zip(spline.points, coords, strict=True):
        p.co = (*co, 1)
    d.materials.append(mat)
    obj = bpy.data.objects.new(name, d)
    group.objects.link(obj)
    obj.location = CENTER
    obj.visible_shadow = False
    obj.visible_glossy = False
    obj.visible_diffuse = False
    return obj


def _flow(group):
    line = _flow_material(1.8)
    streak = _flow_material(8.5)
    count = 0
    for band in range(-3, 4):
        coords = [path(-2.98 + 5.96 * i / 138, band) for i in range(139)]
        curve = _trace(
            group, "Steam • trace", coords, 0.005 if band % 2 else 0.007, line
        )
        for i, p in enumerate(curve.data.splines[0].points):
            p.radius = min(1, i / 18, (138 - i) / 18)
        for n in range(-6, 8, 2):
            k = n + band * 0.41
            if transit(1, k) < -3 or transit(0, k) > 3:
                continue
            marker = _trace(
                group,
                "Steam • pulse",
                [(-0.26, 0, 0), (-0.14, 0, 0), (-0.028, 0, 0), (0, 0, 0)],
                0.018,
                streak,
            )
            for p, r in zip(
                marker.data.splines[0].points, [0.04, 0.50, 1, 0.12], strict=True
            ):
                p.radius = r
            count += 1
            for frame in range(1, 97):
                t = (frame - 1) / 95
                x = transit(t, k)
                here = Vector(path(x, band))
                delta = here - Vector(path(x - 0.18, band))
                scale = min(1, max(0, (3 - abs(x)) / 0.38))
                marker.location = CENTER + here
                marker.rotation_euler = delta.to_track_quat("X", "Z").to_euler()
                marker.scale = (scale, scale, scale)
                for key in ("location", "rotation_euler", "scale"):
                    marker.keyframe_insert(key, frame=frame)
    return count


def _camera(scene, group):
    d = bpy.data.cameras.new("Steam • 36 mm gate")
    obj = bpy.data.objects.new("Steam • traversal", d)
    group.objects.link(obj)
    scene.camera = obj
    d.dof.use_dof = True
    d.dof.aperture_fstop = 3.2
    d.sensor_width = 36
    obj.rotation_mode = "QUATERNION"
    for frame in range(1, 97):
        v = (frame - 1) / 95
        t = v * v * (3 - 2 * v)
        obj.location = CENTER + Vector(
            (-4.7 + 7.2 * t, -11.25 + 5.28 * t, 4.4 - 2.6 * t)
        )
        focus = CENTER + Vector((-0.11 + 0.76 * t, -0.25 - 0.67 * t, 0.05 + 0.47 * t))
        direction = focus - obj.location
        obj.rotation_quaternion = direction.to_track_quat("-Z", "Y")
        d.lens = 46 + 8 * t
        d.dof.focus_distance = direction.length
        obj.keyframe_insert("location", frame=frame)
        obj.keyframe_insert("rotation_quaternion", frame=frame)
        d.keyframe_insert("lens", frame=frame)
        d.dof.keyframe_insert("focus_distance", frame=frame)


def setup(scene):
    """Replace the service exhibit in memory; preserve hall, lights, and materials."""
    if scene.objects.get("FT • Turbine shaft") is None or bpy.data.collections.get(
        PREFIX
    ):
        raise ValueError("需要未改编的拆检展示副本")
    if (
        scene.frame_start,
        scene.frame_end,
        scene.render.fps,
        scene.render.fps_base,
    ) != (1, 96, 24, 1):
        raise ValueError("通流段需要 96 帧、24 fps")
    workshop = bpy.data.collections["FT • Workshop"]
    for obj in scene.objects:
        if obj.type == "MESH" and obj.name not in workshop.all_objects:
            obj.hide_render = True
            obj.hide_set(True)
    group = bpy.data.collections.new(PREFIX)
    scene.collection.children.link(group)
    rotor = bpy.data.objects.new("Steam • rotor", None)
    group.objects.link(rotor)
    rotor.location = CENTER
    for f in (0, 97):
        rotor.rotation_euler.x = tau * RPM / 60 * (f - 1) / 24
        rotor.keyframe_insert("rotation_euler", index=0, frame=f)
    action = rotor.animation_data.action
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in bag.fcurves:
                    for p in fc.keyframe_points:
                        p.interpolation = "LINEAR"
    rows = _chamber(group, rotor)
    count = _flow(group)
    _camera(scene, group)
    scene.frame_set(1)
    return {
        "kind": "three_stage_section",
        "scope": "独立轴流级剖面教学几何，检修原件未通汽。暖冷光迹投影至叶尖扫掠区外以提示比总焓变化，非实测流线、蒸汽颜色、工况或 CFD。",
        "rows": rows,
        "rpm": RPM,
        "energy": expansion(),
        "tracers": count,
        "direction": "+X",
    }
