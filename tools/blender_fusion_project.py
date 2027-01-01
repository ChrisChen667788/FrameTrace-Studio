"""Bake a self-contained Cycles scene from the verified teaching assembly and DEM."""

import json
import math
import sys
from pathlib import Path

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.fusion import (
    CUTS,
    LENGTH,
    NAMES,
    SCALE,
    angle,
    gap,
    moment,
    particle_types,
    sha,
    world,
)
from frametrace.surface_study import apply_surface
from tools.blender_process_finish import TYPES
from tools.blender_process_shot import device
from tools.blender_scene_worker import surf
from tools.process_mill import _caps, _lighting, _mesh, _object, _section


def animate(owner, name, pairs):
    for f, v in pairs:
        setattr(owner, name, v)
        owner.keyframe_insert(data_path=name, frame=f)


def window(ob, first=481, last=1200, hide=False):
    ob.hide_set(False)
    keys = [(first - 1, not hide), (first, hide), (last, hide), (last + 1, not hide)]
    for prop in ("hide_render", "hide_viewport"):
        animate(ob, prop, keys)


def section(sc, c, finish):
    for role, prefix in TYPES.items():
        original = next(
            m for m in bpy.data.materials if m.name.startswith(prefix) and m.users
        )
        original.user_remap(apply_surface(original, role, finish))
    on = [o for o in sc.objects["Mill.Drum"].children if not o.hide_render]
    changed = _section(sc)
    for o in on:
        if o.hide_render:
            window(o, hide=True)
    count = 0
    for m in bpy.data.materials:
        if m.name.startswith("FT window • "):
            nodes = m.node_tree.nodes
            width = next(
                n
                for n in nodes
                if n.type == "MATH"
                and n.operation == "LESS_THAN"
                and n.location.y == 920
            )
            animate(
                width.inputs[1],
                "default_value",
                [(480, 0.0), (481, 2.755), (1200, 2.755), (1201, 0.0)],
            )
            count += 1
    if not count or count != changed:
        raise ValueError("missing cut shader")
    _caps(c)
    _lighting(c)
    for o in c.objects:
        window(o)


def specimen(c, tag, metal, mat, i):
    data = bpy.data.meshes.new(tag)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=4 if metal else 2, radius=1.0)
    if not metal:
        for v in bm.verts:
            x, y, z = v.co
            v.co *= 0.963 + 0.036 * math.sin(13 * x + 7 * y + 6 * z + i)
    bm.to_mesh(data)
    bm.free()
    for p in data.polygons:
        p.use_smooth = metal
    data.materials.append(mat)
    return _object(c, tag, data)


def solids(c, rows, kinds):
    steel, _ = surf("FT Steel", "#B7C7D7", 0.905, 0.18)
    ores = []
    for tint in ("#915C35", "#C88F54", "#724432", "#957554"):
        ore, bs = surf("FT Mineral", tint, 0.16, 0.32)
        tree = ore.node_tree
        tex = tree.nodes.new("ShaderNodeTexNoise")
        tex.location = (-800, -260)
        tex.inputs["Scale"].default_value = 30
        bump = tree.nodes.new("ShaderNodeBump")
        bump.inputs["Distance"].default_value = 0.003
        bump.inputs["Strength"].default_value = 0.47
        bump.location = (-440, -300)
        tree.links.new(tex.outputs["Fac"], bump.inputs["Height"])
        tree.links.new(bump.outputs[0], bs.inputs["Normal"])
        ores.append(ore)
    for i, p in enumerate(rows[480]["particles"]):
        o = specimen(
            c,
            f"Grain {i:02}",
            kinds[i] == "steel",
            steel if kinds[i] == "steel" else ores[i // 4 % 4],
            i,
        )
        o["ft_grain"] = i
        o["ft_kind"] = kinds[i]
        o.scale = (p[3],) * 3
        window(o)
        animate(
            o, "location", ((r["frame"], r["particles"][i][:3]) for r in rows[480:1200])
        )


def liquid(c, rows):
    stream = rows[960:1200]
    mat, _ = surf("FT Surface", "#29727B", 0.41, 0.18)
    tree = mat.node_tree
    mix = tree.nodes.new("ShaderNodeMixShader")
    tr = tree.nodes.new("ShaderNodeBsdfTransparent")
    out = tree.get_output_node("CYCLES").inputs["Surface"]
    tree.links.new(out.links[0].from_socket, mix.inputs[1])
    tree.links.new(tr.outputs[0], mix.inputs[2])
    mix.inputs[0].default_value = 0.72
    tree.links.new(mix.outputs[0], out)
    grid = [(p, p + 48, p + 49, p + 1) for p in range(23 * 48) if (p + 1) % 48]
    ob = _mesh(c, "Surface 48x24", stream[0]["water"], grid)
    ob.data.materials.append(mat)
    window(ob, 961)
    ob.shape_key_add(name="Basis")
    for r in stream:
        f = r["frame"]
        key = ob.shape_key_add(name=f"Frame {f}", from_mix=False)
        key.data.foreach_set("co", np.asarray(r["water"], dtype="f").ravel())
        animate(key, "value", [(f - 1, 0.0), (f, 1.0), (f + 1, 0.0)])
    ink, bs = surf("FT Advection", "#3AFFEA", 0.25, 0.37)
    bs.inputs["Emission Color"].default_value = (0.03, 0.86, 0.72, 1)
    bs.inputs["Emission Strength"].default_value = 1.5
    arrow = bpy.data.meshes.new("Arrow")
    bm = bmesh.new()
    for a, b, r1, r2 in ((0, 0.76, 0.008, 0.008), (0.76, 1, 0.03, 0)):
        bmesh.ops.create_cone(
            bm,
            cap_ends=True,
            segments=10,
            radius1=r1,
            radius2=r2,
            depth=b - a,
            matrix=Matrix.Translation((0, 0, (a + b) / 2)),
        )
    bm.to_mesh(arrow)
    bm.free()
    arrow.materials.append(ink)
    for i in range(32):
        obj = _object(c, f"Flow {i:02}", arrow)
        window(obj, 961)
        obj.rotation_mode = "QUATERNION"
        for row in stream:
            v = row["flow"][i]
            d = Vector(v[3:])
            q = d.to_track_quat("Z", "Y")
            q.make_compatible(obj.rotation_quaternion)
            for key, val in (
                ("location", v[:3]),
                ("scale", (1.0, 1.0, max(1e-6, d.length))),
                ("rotation_quaternion", q),
            ):
                animate(obj, key, [(row["frame"], val)])


def cameras(sc, c, rows):
    sc.timeline_markers.clear()
    for k, f in enumerate(CUTS):
        data = bpy.data.cameras.new(NAMES[k])
        cam = _object(c, "Camera • " + NAMES[k], data)
        cam.rotation_mode = "QUATERNION"
        data.sensor_width = 36
        data.clip_start = 0.025
        data.clip_end = 150
        data.dof.use_dof = True
        data.dof.aperture_blades = 9
        sc.timeline_markers.new(NAMES[k], frame=f).camera = cam
        if not k:
            sc.camera = cam
        for row in rows[f - 1 : f + 239]:
            matrix = Matrix(np.array(row["camera"]).reshape(4, 4))
            q = matrix.to_quaternion()
            q.make_compatible(cam.rotation_quaternion)
            for obj, attr, value in [
                (cam, "location", matrix.translation),
                (cam, "rotation_quaternion", q),
                (data, "lens", row["lens"]),
                (data.dof, "focus_distance", row["distance"]),
            ]:
                animate(obj, attr, [(row["frame"], value)])
            data.dof.aperture_fstop = row["fstop"]


def build(sc, root, rows):
    sc.frame_set(1)
    sc.frame_start = 1
    sc.frame_end = LENGTH
    sc.render.fps = 24
    sc.render.fps_base = 1.0
    sc.render.resolution_x = 3840
    sc.render.resolution_y = 2160
    sc.render.resolution_percentage = 100
    sc.render.filepath = "//cycles/master/"
    sc.render.image_settings.file_format = "PNG"
    sc.render.use_motion_blur = True
    sc.render.motion_blur_shutter = 0.36
    sc.render.engine = "CYCLES"
    sc.cycles.transparent_max_bounces = 24
    sc.cycles.samples = 64
    sc.cycles.use_denoising = True
    sc.cycles.use_adaptive_sampling = True
    sc.cycles.adaptive_threshold = 0.02
    sc["ft_source"] = sha(root / "physics/input.json")
    sc["ft_map"] = sha(root / "work/preview/frames.json")
    sc["ft_note"] = (
        "局部计算域。粒元、钢球及液面按 1.935 倍在筒体中段展示。未做实机标定。"
    )

    def group(tag):
        c = bpy.data.collections.new(tag)
        sc.collection.children.link(c)
        return c

    section(
        sc,
        group("31 • 剖切与补光"),
        json.loads((root / "physics/finish.json").read_bytes()),
    )
    for name, ratio in [("Mill.Drum", 1), ("Mill.Drive", -164 / 23)]:
        obj = sc.objects[name]
        obj.animation_data_clear()
        obj.rotation_mode = "XYZ"
        animate(
            obj,
            "rotation_euler",
            [(f, (angle(f) * ratio, 0, 0)) for f in range(1, LENGTH + 1)],
        )
    cameras(sc, group("32 • 六机位"), rows)
    solids(
        group("33 • 矿团与钢球"),
        rows,
        particle_types(json.loads((root / "physics/input.json").read_bytes())),
    )
    liquid(group("34 • 液面与流向"), rows)
    for action in bpy.data.actions:
        if not action.users:
            continue
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    for curve in bag.fcurves:
                        if curve.data_path in ("hide_render", "hide_viewport"):
                            continue
                        for point in curve.keyframe_points:
                            point.interpolation = "LINEAR"
    sc.frame_set(1)
    bpy.context.preferences.filepaths.save_version = 0
    dest = root / "work/湿磨装配.blend"
    if dest.exists():
        raise FileExistsError(dest)
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True)
    print("BUILD", len(sc.objects), sc["ft_map"], flush=True)


def verify(sc, root, rows):
    if sha(root / "physics/input.json") != sc["ft_source"] or sc["ft_map"] != sha(
        root / "work/preview/frames.json"
    ):
        raise ValueError("wrong file pair")
    if bpy.data.libraries or bpy.utils.blend_paths(absolute=True, packed=False):
        raise ValueError("unpacked assets")
    dense = json.loads((root / "physics/ticks.json").read_bytes())
    if dense["source"] != sc["ft_source"]:
        raise ValueError("wrong ticks")
    grains = [sc.objects[f"Grain {i:02}"] for i in range(54)]
    for ob, kind in zip(
        grains,
        particle_types(json.loads((root / "physics/input.json").read_bytes())),
        strict=True,
    ):
        if ob["ft_kind"] != kind or not ob.active_material.name.startswith(
            "FT Steel" if kind == "steel" else "FT Mineral"
        ):
            raise ValueError("Particle shader assignment")
    surface = sc.objects["Surface 48x24"]
    water = np.empty((1152, 3), "f")
    report = []
    for f, row in enumerate(rows, 1):
        sc.frame_set(f)
        shot, _u, t = moment(f)
        if sc.camera.data.name != NAMES[shot] or row["tick"] != t or row["frame"] != f:
            raise ValueError((f, sc.camera.name))
        if (not surface.hide_render) != (shot == 4) or any(
            o.hide_render != (t is None) for o in grains
        ):
            raise ValueError(f"visibility at {f}")
        error = math.dist(sc.camera.matrix_world.translation, row["camera"][3:12:4])
        if (
            abs(sc.camera.data.dof.focus_distance - row["distance"]) > 1e-5
            or abs(sc.camera.data.lens - row["lens"]) > 1.0e-5
        ):
            raise ValueError(f"lens {f}")
        if (
            abs(sc.objects["Mill.Drum"].rotation_euler.x - angle(f)) > 1e-5
            or abs(sc.objects["Mill.Drive"].rotation_euler.x + angle(f) * 164 / 23)
            > 1e-5
        ):
            raise ValueError(f"drive {f}")
        sep = None
        if t is not None:
            xyz = [tuple(o.matrix_world.translation) for o in grains]
            error = max(
                error,
                max(
                    math.dist(x, world(*p))
                    for x, p in zip(xyz, dense["positions"][str(t)], strict=True)
                ),
            )
            radii = [o.scale.x for o in grains]
            error = max(
                error,
                max(
                    abs(r - q * SCALE)
                    for r, q in zip(radii, dense["radii"], strict=True)
                ),
            )
            sep = gap(xyz, radii) / SCALE
        if shot == 4:
            ev = surface.evaluated_get(bpy.context.evaluated_depsgraph_get())
            ev.data.vertices.foreach_get("co", water.ravel())
            error = max(
                error,
                float(np.max(np.linalg.norm(water - np.array(row["water"]), axis=1))),
            )
        if error > 1e-5:
            raise ValueError((f, error))
        report.append(
            {"frame": f, "view": NAMES[shot], "error_m": error, "min_gap_m": sep}
        )
        if f % 120 == 0:
            print("PASS", f, flush=True)
    out = root / "review/geometry.json"
    out.write_text(json.dumps(report, allow_nan=False))
    print(
        len(report),
        max(a["error_m"] for a in report),
        min(a["min_gap_m"] for a in report if a["min_gap_m"] is not None),
    )


def render(sc, root, width, n, *frames):
    device(sc, "METAL")
    sc.render.resolution_x = int(width)
    sc.render.resolution_y = int(width) * 9 // 16
    sc.cycles.samples = int(n)
    sc.render.image_settings.color_depth = "8"
    sc.render.image_settings.color_mode = "RGB"
    for f in frames:
        sc.frame_set(int(f))
        sc.render.filepath = str(root / f"work/cycles/{width}-{int(f):04d}.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    root, mode, *args = sys.argv[sys.argv.index("--") + 1 :]
    root = Path(root)
    sc = bpy.context.scene
    rows = json.loads((root / "work/preview/frames.json").read_bytes())
    if mode == "build":
        build(sc, root, rows)
    elif mode == "verify":
        verify(sc, root, rows)
    elif mode == "render":
        render(sc, root, *args)
    else:
        raise ValueError(mode)
