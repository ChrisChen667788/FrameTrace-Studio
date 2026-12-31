"""Blender-only assembly builder. Never evaluate model output as a script."""

import hashlib
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.assembly_direction import FPS, N, parse, poses
from tools.blender_scene_worker import rgb, surf


def texture(mat, f, rough, scale, depth, brushed=False):
    tree = mat.node_tree
    bs = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bs is None:
        return

    def add(kind, x, y):
        n = tree.nodes.new("ShaderNode" + kind)
        n.location = (bs.location.x + x, bs.location.y + y)
        n.label = "FT · " + kind
        return n

    link = tree.links.new
    coord = add("TexCoord", -1320, -690)
    grain = add("TexNoise", -825, -620)
    grain.inputs["Scale"].default_value = scale
    grain.inputs["Detail"].default_value = 2.5
    vec = coord.outputs["Object"]
    if brushed:
        m = add("Mapping", -1080, -590)
        m.inputs["Scale"].default_value = (0.15, 1, 1)
        link(vec, m.inputs[0])
        vec = m.outputs[0]
        bs.inputs["Anisotropic"].default_value = 0.35
    link(vec, grain.inputs[0])
    bump = add("Bump", -340, -680)
    bump.inputs["Strength"].default_value = f["grain"]
    bump.inputs["Distance"].default_value = depth
    link(grain.outputs["Fac"], bump.inputs["Height"])
    if bs.inputs["Normal"].links:
        link(bs.inputs["Normal"].links[0].from_socket, bump.inputs["Normal"])
    link(bump.outputs[0], bs.inputs["Normal"])
    clouds = add("TexNoise", -820, -1020)
    clouds.inputs["Scale"].default_value = 5.5
    clouds.inputs["Detail"].default_value = 4
    link(coord.outputs["Object"], clouds.inputs[0])
    remap = add("MapRange", -540, -1040)
    span = f["wear"] * 0.68
    remap.inputs["To Min"].default_value = max(0.06, rough - span)
    remap.inputs["To Max"].default_value = min(0.92, rough + span)
    link(clouds.outputs["Fac"], remap.inputs[0])
    link(remap.outputs[0], bs.inputs["Roughness"])


def finish(kind, f):
    changed = []
    for mat in list(bpy.data.materials):
        if not mat.node_tree or not mat.users:
            continue
        name = mat.name
        bs = next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
        if not bs:
            continue
        cast = f["cast_rough"]
        polished = f["polished_rough"]
        if kind == "mill":
            if "机加工钢" in name or "角焊缝" in name:
                texture(mat, f, polished, 310, 0.00016, True)
            elif any(
                k in name
                for k in (
                    "筒体",
                    "铸件",
                    "护板",
                    "机架",
                    "电机",
                    "泵 ·",
                    "排矿罩",
                    "安全黄",
                    "端环",
                )
            ):
                texture(mat, f, cast, 118, 0.00085)
            else:
                continue
        else:
            lookup = {
                "blade": ("#CBD8E2", 0.94, polished, True),
                "steel": ("#8F9CA3", 0.89, polished + 0.04, True),
                "bright": ("#CBD3D7", 0.91, polished + 0.06, True),
                "flange": ("#6E818B", 0.86, polished + 0.09, True),
                "cast": ("#455E68", 0.51, cast, False),
                "patina": ("#3C5660", 0.47, cast, False),
                "dark": ("#33414D", 0.73, 0.36, False),
                "bronze": ("#B79A70", 0.86, 0.38, False),
                "base": ("#536978", 0.4, cast, False),
                "gold": ("#DD8B29", 0.25, 0.36, False),
                "foot": ("#606C73", 0.47, 0.49, False),
                "red": ("#9D452F", 0.4, 0.42, False),
            }
            if name not in lookup:
                continue
            color, metal, r, br = lookup[name]
            for attr, value in (("Base Color", rgb(color)), ("Metallic", metal)):
                for wire in list(bs.inputs[attr].links):
                    mat.node_tree.links.remove(wire)
                bs.inputs[attr].default_value = value
            mat.diffuse_color = rgb(color)
            texture(mat, f, r, 290 if br else 120, 0.00016 if br else 0.00115, br)
        changed.append(name)
    return changed


def hall(scene, kind, design):
    """Free-standing scenery. No parenting or edits to the machine."""
    h = design["hall"]
    mill = kind == "mill"
    z = 0 if mill else -0.12
    s = 1 if mill else 0.61
    collection = bpy.data.collections.new("FT • Workshop")
    scene.collection.children.link(collection)
    cache = {}

    def box(name, center, dims, mat):
        key = (dims, mat.name)
        if key not in cache:
            m = bpy.data.meshes.new(name)
            a, b, c = (q * s / 2 for q in dims)
            vertices = [
                (i * a, j * b, k * c) for k in (-1, 1) for j in (-1, 1) for i in (-1, 1)
            ]
            m.from_pydata(
                vertices,
                [],
                [
                    (0, 2, 3, 1),
                    (4, 5, 7, 6),
                    (0, 1, 5, 4),
                    (3, 2, 6, 7),
                    (2, 0, 4, 6),
                    (1, 3, 7, 5),
                ],
            )
            m.materials.append(mat)
            cache[key] = m
        obj = bpy.data.objects.new(name, cache[key])
        collection.objects.link(obj)
        x, y, height = center
        obj.location = (x * s, y * s, z + height * s)
        return obj

    wall = surf("Painted concrete", h["wall"], 0.12, 0.68)[0]
    slab = surf("Sealed slab", h["floor"], 0.17, 0.47)[0]
    floor_shader = slab.node_tree.nodes["Principled BSDF"]
    floor_shader.inputs["Base Color"].default_value = (
        *(v * 0.48 for v in rgb(h["floor"])[:3]),
        1.0,
    )
    texture(slab, design["surface"], 0.35, 16, 0.003)
    rail = surf("Cold rolled steel", "#344753", 0.63, 0.41)[0]
    joint = surf("Expansion joint", "#222F37", 0.1, 0.75)[0]
    paint = surf("Aisle paint", "#D09D45", 0.04, 0.52)[0]
    pipe = surf("Utility zinc", "#758993", 0.7, 0.35)[0]

    def glow(name, color, power):
        mat, shader = surf(name, color, 0.15, 0.25)
        shader.inputs["Emission Color"].default_value = rgb(color)
        shader.inputs["Emission Strength"].default_value = power
        mat.cycles.emission_sampling = "NONE"
        return mat

    glass = glow("Clerestory", h["window"], h["window_strength"] * 0.61)
    tube = glow("Linear light", h["practical"], 5)
    if mill:
        ground = bpy.data.objects.get("影棚地面")
        if ground:
            ground.data.materials.clear()
            ground.data.materials.append(slab)
    else:
        box("Slab", (0, 0, -0.12), (100, 100, 0.24), slab)
    for coord in range(-30, 31, 5):
        box("Saw cut", (coord, 0, 0.0008), (0.017, 65, 0.001), joint)
        box("Saw cut", (0, coord, 0.0008), (65, 0.017, 0.001), joint)
    for x0 in (-15, 12):
        box("Lane", (x0, 0, 0.002), (0.105, 45, 0.002), paint)
    for y0 in (-10, 9):
        box("Lane", (-1.5, y0, 0.002), (27, 0.105, 0.002), paint)
    for x in (-17, 15):
        for y in (-12, -5, 2, 9):
            box("Column", (x, y, 8.2), (0.42, 0.56, 16.4), rail)
            box("Column shoe", (x, y, 0.5), (0.81, 0.85, 1), wall)
            box("Hazard band", (x, y, 1.15), (0.44, 0.58, 0.17), paint)
            box("Vertical flange", (x + 0.225, y, 8.2), (0.06, 0.72, 16.4), pipe)
    for y in (-13.5, -12.5):
        for level in (2.8, 3.85, 4.35):
            box(
                "Gallery",
                (0, y, level),
                (54, 0.065, 0.067),
                paint if level > 3 else rail,
            )
        for x in range(-27, 28, 2):
            box("Baluster", (x, y, 3.56), (0.044, 0.055, 1.56), paint)
        for x in range(-25, 28, 5):
            box("Pier", (x, y, 1.35), (0.18, 0.18, 2.7), rail)
    box("Walkway", (0, -13, 2.73), (54, 1.14, 0.18), rail)
    for x in (-19, 20):
        for level in (1.8, 2.54, 3.28):
            box("Utility line", (x, -4, level), (0.37, 27, 0.37), pipe)
    for x in range(-26, 27, 4):
        box("Fixture", (x, -16.9, 8.9), (2.1, 0.25, 0.22), rail)
        box("Strip light", (x, -16.8, 8.74), (1.98, 0.16, 0.075), tube)
    for sign in (-1, 1):
        box("Side wall", (sign * 29, 0, 10), (0.24, 72, 22), wall)
    box("End wall", (0, -19, 10), (58, 0.3, 22), wall)
    box("Roof", (0, 0, 20), (60, 70, 0.28), wall)
    for x in range(-28, 29, 4):
        box("Frame", (x, -18.46, 10), (0.26, 0.53, 20), rail)
        box("Beam", (x, 0, 18.65), (0.34, 50, 0.58), rail)
        if x < 28:
            for height in (5.6, 12.7):
                box("Daylight", (x + 2, -18.72, height), (3.53, 0.07, 4.1), glass)
                for k in (-1, 0, 1):
                    box("Bar", (x + 2, -18.57, height + k), (3.6, 0.07, 0.052), rail)
                box("Bar", (x + 2, -18.55, height), (0.063, 0.08, 4.2), rail)
    for height in (1.6, 2.12, 8.5, 8.85, 9.2):
        box("Service duct", (0, -17.93, height), (57, 0.25, 0.25), pipe)
    for x in (-19, -10, 0, 10, 19):
        for y in (-12, -4, 4, 12):
            box("Canopy", (x, y, 15.8), (3.4, 0.6, 0.22), rail)
            box("Batten", (x, y, 15.66), (3.17, 0.43, 0.07), tube)
            for off in (-1.3, 1.3):
                box("Hanger", (x + off, y, 17.2), (0.045, 0.045, 2.8), pipe)
    # Hard strips high up are visible as controlled reflections on polished metal.
    return len(collection.objects)


def lights(scene, kind, design):
    s = 1 if kind == "mill" else 0.6
    focus = Vector((0, 0, 3.35) if kind == "mill" else (0, 2.45, 1.5))
    scene.world = bpy.data.worlds.new("Workshop bounce")
    scene.world.use_nodes = True
    bg = scene.world.node_tree.nodes["Background"]
    bg.inputs["Strength"].default_value = design["hall"]["ambient"]
    bg.inputs["Color"].default_value = rgb("#D1D9E7")

    def area(name, p, t, power, width, height, color):
        data = bpy.data.lights.new(name, "AREA")
        o = bpy.data.objects.new(name, data)
        scene.collection.objects.link(o)
        o.location = p
        o.rotation_euler = (Vector(t) - Vector(p)).to_track_quat("-Z", "Y").to_euler()
        data.shape = "RECTANGLE"
        data.size = width
        data.size_y = height
        data.energy = power
        data.color = rgb(color)[:3]

    for name, row, power in zip(
        ("Key", "Fill", "Rim", "Crown"),
        design["lights"],
        (3400, 1850, 7500, 1900),
        strict=True,
    ):
        a, e, k, w, h, color = row
        a = math.radians(a + 10)
        e = math.radians(e)
        v = Vector((math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)))
        area(
            name,
            focus + v * (11.6 * s),
            focus,
            power * s * s * k,
            w * 9 * s,
            h * 9 * s,
            color,
        )
    for x in (-13, 0, 13):
        area(
            "North windows",
            (x * s, -16 * s, 10 * s),
            (x * s, 1, 1),
            3200 * s * s,
            8 * s,
            6 * s,
            design["hall"]["window"],
        )
    for x in (-16, 16):
        area(
            "Aisle",
            (x * s, 3 * s, 14 * s),
            (x * s, 1, 1),
            1200 * s * s,
            5 * s,
            2 * s,
            design["hall"]["practical"],
        )


def camera(scene, kind, design, drive):
    cam = bpy.data.objects.new("FT • Tracking", bpy.data.cameras.new("FT • Gate"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.rotation_mode = "QUATERNION"
    lens = cam.data
    lens.sensor_fit = "HORIZONTAL"
    lens.sensor_width = 36
    lens.clip_start = 0.035
    lens.clip_end = 180
    lens.dof.use_dof = True
    lens.dof.aperture_fstop = 2.8 if kind == "turbine" else 3.5
    track = poses(kind, design, drive=drive)
    prev = None
    for row in track:
        frame = row["frame"]
        cam.location = row["position"]
        q = (Vector(row["target"]) - cam.location).to_track_quat("-Z", "Y")
        if prev and q.dot(prev) < 0:
            q.negate()
        cam.rotation_quaternion = q
        prev = q
        lens.lens = row["lens"]
        lens.dof.focus_distance = row["distance"]
        cam.keyframe_insert("location", frame=frame)
        cam.keyframe_insert("rotation_quaternion", frame=frame)
        lens.keyframe_insert("lens", frame=frame)
        lens.dof.keyframe_insert("focus_distance", frame=frame)
    return track


def configure(sc, opts):
    sc.render.engine = "CYCLES"
    sc.render.fps = FPS
    sc.render.fps_base = 1
    sc.frame_start = 1
    sc.frame_end = N
    sc.frame_step = 1
    sc.use_preview_range = False
    sc.render.resolution_percentage = 100
    sc.render.use_border = False
    sc.render.pixel_aspect_x = sc.render.pixel_aspect_y = 1
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.image_settings.color_depth = "8"
    sc.render.image_settings.compression = 12
    sc.render.use_compositing = False
    sc.render.use_sequencer = False
    sc.render.use_motion_blur = False
    sc.render.use_persistent_data = True
    sc.render.use_stamp = False
    sc.render.use_stamp_filename = False
    sc.cycles.max_bounces = 4
    sc.cycles.diffuse_bounces = 2
    sc.cycles.glossy_bounces = 2
    sc.cycles.seed = 41
    sc.cycles.use_adaptive_sampling = False
    sc.cycles.use_denoising = True
    sc.cycles.denoiser = "OPENIMAGEDENOISE"
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    sc.view_settings.exposure = -0.88 if not opts["reference"] else 0
    sc.view_settings.gamma = 1
    device = opts["device"]
    sc.cycles.device = "CPU"
    if device != "CPU":
        prefs = bpy.context.preferences.addons["cycles"].preferences
        prefs.compute_device_type = device
        prefs.refresh_devices()
        for dev in prefs.devices:
            dev.use = dev.type == device
        if not any(d.use for d in prefs.devices):
            raise ValueError("需要可用的渲染设备")
        sc.cycles.device = "GPU"


def settings(sc, width, samples):
    sc.render.resolution_x = width
    sc.render.resolution_y = width * 9 // 16
    sc.cycles.samples = samples


def main(root):
    opts = json.loads((root / "settings.json").read_bytes())
    kind = opts["kind"]
    design = parse((root / "direction.json").read_text(encoding="utf-8"))
    src = Path(bpy.data.filepath)
    if hashlib.sha256(src.read_bytes()).hexdigest() != opts["source_sha256"]:
        raise ValueError("输入工程已变化")
    if kind == "mill":
        from tools.assembly_mill import setup
    elif kind == "turbine":
        from tools.assembly_turbine import setup
    else:
        raise ValueError("未支持的工程")
    sc = bpy.context.scene
    sc.frame_set(1)
    original = len(sc.objects)
    rig = setup(sc, N, FPS)
    sc.timeline_markers.clear()
    configure(sc, opts)
    sc.frame_set(1)
    art = not opts["reference"]
    changed = []
    props = 0
    for o in list(sc.objects):
        if o.type in ("LIGHT", "CAMERA"):
            o.hide_render = art or o.type == "CAMERA"
            o.hide_set(o.hide_render)
    if art:
        changed = finish(kind, design["surface"])
        props = hall(sc, kind, design)
        lights(sc, kind, design)
    elif kind == "turbine":
        for o in sc.objects:
            if o.name.startswith("展台"):
                o.hide_render = False
    drive = opts.get("drive", False)
    if drive:
        from tools.assembly_mill import study_view

        rig.update(study_view(sc))
    motion = camera(sc, kind, design, drive)
    for f, name in [(1, "Establish"), (49, "Track"), (96, "Detail")]:
        sc.timeline_markers.new(name, frame=f)
    sc.frame_set(49)
    sc.render.filepath = "//renders/frame-"
    settings(sc, opts["width"], opts["samples"])
    blend = root / "scene.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend), relative_remap=True)
    doc = {
        "frames": N,
        "fps": FPS,
        "rig": rig,
        "motion": motion,
        "blend_sha256": hashlib.sha256(blend.read_bytes()).hexdigest(),
        "settings": opts,
        "blender": bpy.app.version_string,
        "original_objects": original,
        "environment_objects": props,
        "surfaces": changed,
    }
    (root / "assembly.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8"
    )
    for k, frame in [("start", 1), ("hero", 49), ("end", N)]:
        sc.frame_set(frame)
        sc.render.filepath = str(root / (k + ".png"))
        bpy.ops.render.render(write_still=True)
    if opts["motion"]:
        settings(sc, opts["film_width"], opts["film_samples"])
        (root / "frames").mkdir()
        sc.render.filepath = str(root / "frames" / "####")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    main(Path(sys.argv[sys.argv.index("--") + 1]).resolve())
