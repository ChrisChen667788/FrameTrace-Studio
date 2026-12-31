"""Blender-only material coupon test. Run in a fresh factory process on CPU."""

import argparse
import json
import sys
from math import cos, pi, sin
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.scene_direction import _unique
from frametrace.surface_study import CHANNELS, MARKER, apply_surface, recipe

PAINT = {
    "drum": (0.29, 0.33, 0.36),
    "motor": (0.075, 0.23, 0.26),
    "ring": (0.23, 0.13, 0.095),
    "yellow": (0.76, 0.38, 0.028),
}


def args(argv):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--finish", type=Path, help="Trusted local photo-finish JSON")
    p.add_argument("--role", choices=PAINT, action="append")
    p.add_argument("--wear", type=float, default=0.5)
    p.add_argument("--oil", type=float, default=0.48)
    p.add_argument("--render", action="store_true", help="Also render CPU previews")
    return p.parse_args(argv)


def plan(options):
    roles = options.role or list(PAINT)
    if len(set(roles)) != len(roles):
        raise ValueError("Specify each role once")
    path = options.finish
    source = None
    if path is not None:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256 * 1024:
            raise ValueError("Require a small, regular local appearance report")
        source = json.loads(path.read_bytes(), object_pairs_hook=_unique)
        if not isinstance(source, dict):
            raise ValueError("Require an appearance report")
    controls = {"wear": options.wear, "oil": options.oil}
    for role in roles:
        recipe(role, source, **controls)
    return roles, source, controls


def build(roles):
    import bpy
    from mathutils import Vector

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 12
    scene.cycles.use_denoising = True
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
    scene.cycles.denoising_use_gpu = False
    scene.cycles.seed = 17
    scene.render.threads_mode = "FIXED"
    scene.render.threads = 1
    scene.render.resolution_percentage = 100
    scene.render.resolution_x, scene.render.resolution_y = 640, 360
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.world.color = (0.05, 0.07, 0.095)
    scene.camera.location = (1.55, -7.2, 3.8)
    scene.camera.data.lens = 60
    target = Vector((0, 0, 0.5))

    def aim(obj):
        obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()

    aim(scene.camera)
    for loc, energy, color in (
        ((-3.2, -1.7, 4.7), 470, (0.8, 0.9, 1)),
        ((2.3, 2.7, 4.1), 580, (1, 0.72, 0.38)),
        ((-1.5, 3, 0.9), 170, (0.28, 0.62, 1)),
    ):
        bpy.ops.object.light_add(type="AREA", location=loc)
        obj = bpy.context.object
        obj.data.color = color
        obj.data.shape = "RECTANGLE"
        obj.data.size, obj.data.size_y = 3.8, 0.6
        obj.data.energy = energy
        aim(obj)

    def paint(name, rgb, metal):
        m = bpy.data.materials.new(name)
        if m.node_tree is None:
            m.use_nodes = True
        bs = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bs.inputs["Base Color"].default_value = (*rgb, 1)
        bs.inputs["Metallic"].default_value = metal
        bs.inputs["Roughness"].default_value = 0.38
        return m

    bpy.ops.mesh.primitive_plane_add(size=100)
    bpy.context.object.data.materials.append(paint("Slate", (0.03, 0.04, 0.06), 0.1))
    trim = paint("Turned edge", (0.29, 0.34, 0.39), 0.85)
    coupons = {}
    for i, role in enumerate(roles):
        x = (i - (len(roles) - 1) / 2) * 1.08
        for z, radius, length in (
            (0.67, 0.46, 1.12),
            (0.07, 0.49, 0.14),
            (1.24, 0.49, 0.14),
        ):
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=96, radius=radius, depth=length, location=(x, 0, z)
            )
            obj = bpy.context.object
            bevel = obj.modifiers.new("Fillet", "BEVEL")
            bevel.width, bevel.segments = 0.023, 4
            for poly in obj.data.polygons:
                poly.use_smooth = abs(poly.normal.z) < 0.5
            if length > 1:
                obj.name = "Coupon-" + role
                obj.data.materials.append(paint("Finish-" + role, PAINT[role], 0.26))
                coupons[role] = obj
            else:
                obj.data.materials.append(trim)
        for n in range(6):
            angle = 2 * pi * n / 6
            bpy.ops.mesh.primitive_cylinder_add(
                vertices=6,
                radius=0.045,
                depth=0.046,
                location=(x + 0.37 * cos(angle), 0.37 * sin(angle), 1.326),
            )
            bpy.context.object.data.materials.append(trim)
    return coupons


def verify(roles):
    import bpy

    checked = {}
    for role in roles:
        m = bpy.data.objects["Coupon-" + role].active_material
        nodes = m.node_tree.nodes
        bs = next(n for n in nodes if n.type == "BSDF_PRINCIPLED")
        layer = next(n for n in nodes if n.label == "FT Surface · " + role)
        out = next(n for n in layer.node_tree.nodes if n.type == "GROUP_OUTPUT")
        if any(
            bs.inputs[k].links[0].from_node != layer or not out.inputs[k].is_linked
            for k in CHANNELS
        ) or not all(out.inputs[k].is_linked for k in ("Wear mask", "Oil mask")):
            raise RuntimeError("Layer graph did not survive reopening")
        checked[role] = {"source": m[MARKER], "nodes": len(layer.node_tree.nodes)}
    return checked


def main(options):
    import bpy

    if not bpy.app.background:
        raise RuntimeError("Run this tool only in a new Blender background process")
    roles, finish, controls = plan(options)
    out = options.directory.absolute()
    out.mkdir(exist_ok=False, parents=True)
    bpy.ops.wm.read_factory_settings(use_empty=False)
    for obj in list(bpy.context.scene.objects):
        if obj.type != "CAMERA":
            bpy.data.objects.remove(obj, do_unlink=True)
    coupons = build(roles)

    def render(stem):
        if options.render:
            bpy.context.scene.render.filepath = str(out / (stem + ".png"))
            bpy.ops.render.render(write_still=True)

    render("before")
    for role, obj in coupons.items():
        old = obj.active_material
        obj.active_material = apply_surface(old, role, finish, **controls)
        if MARKER in old:
            raise RuntimeError("Original material changed")
    render("after")
    bpy.context.scene.render.filepath = "//preview"
    path = str(out / "coupons.blend")
    bpy.ops.wm.save_as_mainfile(filepath=path)
    bpy.ops.wm.open_mainfile(filepath=path, load_ui=False, use_scripts=False)
    report = {
        "checked": verify(roles),
        "rendered": options.render,
        "controls": controls,
        "scope": "local-only" if finish else "procedural",
        "measured_pbr": False,
    }
    (out / "surface.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main(args(sys.argv[sys.argv.index("--") + 1 :]))
