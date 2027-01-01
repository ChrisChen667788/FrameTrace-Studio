"""Optional wet aggregate look for the native assembly, never used as a contact mesh."""

import sys
from math import cos, sin
from pathlib import Path
from random import Random

import bmesh
import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.blender_scene_worker import rgb


def fracture_skin(obj, ident):
    # Intersect the unit contact sphere with deterministic, slightly chipped planes.
    rng = Random(ident + 911)
    planes = []
    for _ in range(14):
        normal = Vector(tuple(rng.gauss(0, 1) for _ in range(3))).normalized()
        planes.append((normal, rng.uniform(0.72, 0.962)))
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=5, radius=1)
    for v in bm.verts:
        x, y, z = v.co
        scale = min(
            [1.0] + [limit / d for n, limit in planes if (d := v.co.dot(n)) > limit]
        )
        chip = (
            0.014
            + 0.0075 * cos(27 * x - 13 * y + 8 * z)
            + 0.006 * sin(35 * y + 17 * z - 4 * x + ident)
        )
        v.co *= scale - chip
        if not 0.69 < v.co.length <= 1:
            raise ValueError("ore escaped contact surface")
    bm.to_mesh(obj.data)
    bm.free()
    for f in obj.data.polygons:
        f.use_smooth = True


def finish(mat, steel, index):
    tree = mat.node_tree
    bs = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    # Remove the obsolete smooth-ore bump input before routing the two new bands.
    for n in list(tree.nodes):
        if n.type in {"TEX_NOISE", "BUMP"}:
            tree.nodes.remove(n)
    wire = tree.links.new

    def node(t, x, y, label):
        n = tree.nodes.new("ShaderNode" + t)
        n.label = label
        n.location = x, y
        return n

    uv = node("TexCoord", -1340, 90, "材料坐标").outputs["Generated"]
    rand = node("ObjectInfo", -1340, -330, "单粒偏移").outputs["Random"]

    def noise(y, scale, detail):
        n = node("TexNoise", -1080, y, "不均匀表面")
        n.noise_dimensions = "4D"
        wire(uv, n.inputs["Vector"])
        wire(rand, n.inputs["W"])
        for key, val in [
            ("Scale", scale),
            ("Detail", detail),
            ("Roughness", 0.68),
            ("Distortion", 0.32),
        ]:
            n.inputs[key].default_value = val
        return n.outputs["Fac"]

    coarse = noise(380, 6.1 if steel else 4.4, 6)
    fines = noise(-140, 162 if steel else 92, 4)
    palette = [
        ("#30251C", "#835029", "#A48C6B", "#D5B78B"),
        ("#262126", "#595550", "#896947", "#C7B89C"),
        ("#2E2015", "#63361E", "#9A552C", "#D3AB80"),
        ("#201C18", "#635242", "#8A7361", "#BCB6A8"),
    ]
    colors = ("#4B4239", "#78746F", "#969C9D", "#B6BAB9") if steel else palette[index]
    tint = node("ValToRGB", -735, 460, "氧化层" if steel else "矿物明暗")
    ramp = tint.color_ramp
    ramp.elements.remove(ramp.elements[1])
    for i, position in enumerate([0.28, 0.468, 0.565, 0.688]):
        e = ramp.elements.new(position) if i else ramp.elements[0]
        e.position = position
        e.color = rgb(colors[i])
    wire(coarse, tint.inputs[0])
    wire(tint.outputs[0], bs.inputs["Base Color"])
    rough = node("MapRange", -370, 145, "高光宽度")
    rough.inputs["From Min"].default_value = 0.275
    rough.inputs["From Max"].default_value = 0.711
    rough.inputs["To Min"].default_value = 0.455 if steel else 0.55
    rough.inputs["To Max"].default_value = 0.18 if steel else 0.28
    wire(coarse, rough.inputs[0])
    wire(rough.outputs[0], bs.inputs["Roughness"])
    bs.inputs["Metallic"].default_value = 0.84 if steel else 0.07
    bs.inputs["Coat Weight"].default_value = 0.07 if steel else 0.21
    bs.inputs["Coat Roughness"].default_value = 0.23
    previous = None
    for j, (socket, depth, strength) in enumerate(
        [
            (coarse, 0.00044 if steel else 0.0031, 0.35 if steel else 0.68),
            (fines, 0.00019 if steel else 0.00056, 0.37 if steel else 0.81),
        ]
    ):
        b = node("Bump", -680 + 235 * j, -350, "颗粒纹理" if j else "起伏")
        b.inputs["Distance"].default_value = depth
        b.inputs["Strength"].default_value = strength
        wire(socket, b.inputs["Height"])
        if previous:
            wire(previous, b.inputs["Normal"])
        previous = b.outputs[0]
    wire(previous, bs.inputs["Normal"])
    wire(previous, bs.inputs["Coat Normal"])


def apply(sc, dest):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    done = set()
    for i in range(54):
        grain = sc.objects[f"Grain {i:02}"]
        steel = grain["ft_kind"] == "steel"
        mat = grain.active_material
        if mat not in done:
            finish(mat, steel, (i // 4) % 4)
            done.add(mat)
        if not steel:
            fracture_skin(grain, i)
    if len(done) != 5:
        raise ValueError("unexpected source materials")
    sc["ft_skin"] = "程序化磨蚀及破面近似。外皮内接碰撞球，无实测粒型。"
    sc.render.filepath = "//cycles/finish/"
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True)


if __name__ == "__main__":
    apply(bpy.context.scene, Path(sys.argv[-1]))
