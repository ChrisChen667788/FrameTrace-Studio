"""Render an XY computational slice. Z extrusion is illustrative, not simulated."""

import json
from math import cos, sin, tau
from random import Random

import bmesh
import bpy


def material(name, a, b, metal, rough, scale, bump, coat=0.4):
    mat = bpy.data.materials.new("FT · " + name)
    mat.use_nodes = True
    nt = mat.node_tree
    bs = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
    bs.inputs["Metallic"].default_value = metal
    bs.inputs["Roughness"].default_value = rough
    bs.inputs["Coat Weight"].default_value = coat
    bs.inputs["Coat Roughness"].default_value = 0.095

    def node(n, x, y):
        v = nt.nodes.new("ShaderNode" + n)
        v.location = (bs.location.x + x, bs.location.y + y)
        return v

    link = nt.links.new
    grid = node("TexCoord", -1200, 50)
    raw = node("TexNoise", -950, 45)
    raw.inputs["Detail"].default_value = 5
    raw.inputs["Scale"].default_value = scale
    link(grid.outputs["Generated"], raw.inputs[0])
    ramp = node("ValToRGB", -665, 30)
    for e, c, t in zip(ramp.color_ramp.elements, [a, b], [0.32, 0.69]):
        e.position = t
        e.color = (*c, 1)
    link(raw.outputs["Fac"], ramp.inputs[0])
    link(ramp.outputs[0], bs.inputs["Base Color"])
    grit = node("TexNoise", -935, -335)
    grit.inputs["Scale"].default_value = scale * 11
    grit.inputs["Detail"].default_value = 3.2
    link(grid.outputs["Generated"], grit.inputs[0])
    n = node("Bump", -310, -300)
    n.inputs["Strength"].default_value = 0.33
    n.inputs["Distance"].default_value = bump
    link(grit.outputs["Fac"], n.inputs["Height"])
    link(n.outputs[0], bs.inputs["Normal"])
    return mat


def mesh(name, coords, faces, mat):
    data = bpy.data.meshes.new(name)
    data.from_pydata(coords, [], faces)
    data.update()
    data.materials.append(mat)
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def cylinder(name, r, d, x, y, z, mat, parent=None):
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=96, radius=r, depth=d, location=(x, y, z)
    )
    obj = bpy.context.object
    obj.name = name
    obj.parent = parent
    obj.data.materials.append(mat)
    b = obj.modifiers.new("Machined edge", "BEVEL")
    b.width = min(0.003, d / 5)
    b.segments = 3
    b.harden_normals = True
    obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
    return obj


def liner(sim, mat, accent):
    # Omit the front cover so the cut remains legible.
    rim = bpy.data.objects.new("FT · Liner pivot", None)
    bpy.context.scene.collection.objects.link(rim)
    cylinder("FT · Backing", 1.13, 0.06, 0, 0, -0.142, mat, rim)
    for j in range(32):
        a = j * tau / 32
        verts = []
        faces = []
        for k in range(9):
            angle = a + (0.02 + 0.96 * k / 8) * tau / 32
            for r, z in [(1, 0.11), (1.13, 0.11), (1.13, -0.113), (1, -0.113)]:
                verts.append((r * cos(angle), r * sin(angle), z))
            if k:
                for i in range(4):
                    p = 4 * k + i
                    q = 4 * k + (i + 1) % 4
                    faces.append((p - 4, q - 4, q, p))
        faces.extend([(3, 2, 1, 0), (32, 33, 34, 35)])
        panel = mesh("FT · Liner", verts, faces, mat)
        panel.parent = rim
        bevel = panel.modifiers.new("Chamfer", "BEVEL")
        bevel.width = 0.002
        bevel.segments = 2
        a += tau / 64
        cylinder(
            "FT · Stud",
            0.015,
            0.009,
            1.066 * cos(a),
            1.066 * sin(a),
            0.114,
            accent,
            rim,
        )
    for j in range(sim["lifters"]):
        a = tau * j / sim["lifters"]
        cylinder(
            "FT · Lifter", sim["lifter_radius"], 0.221, cos(a), sin(a), 0, mat, rim
        )
    for f in range(1, len(sim["frames"]) + 1):
        rim.rotation_euler.z = sim["omega"] * (f - 1) / sim["fps"]
        rim.keyframe_insert("rotation_euler", frame=f)


def bodies(sim, mats):
    rng = Random(sim["seed"])
    objects = {}
    parent = {
        idx: event["parent"] for event in sim["events"] for idx in event["children"]
    }
    sphere = None

    def shape(item):
        nonlocal sphere
        ball = item["kind"] == "ball"
        if ball and sphere:
            return sphere
        data = bpy.data.meshes.new("Ball" if ball else "Mineral")
        bm = bmesh.new()
        bmesh.ops.create_icosphere(bm, subdivisions=4 if ball else 3, radius=1)
        if not ball:
            for v in bm.verts:
                v.co *= rng.uniform(0.77, 1)
        bm.to_mesh(data)
        bm.free()
        if ball:
            sphere = data
            for p in data.polygons:
                p.use_smooth = True
        if item["id"] in parent:
            finish = objects[parent[item["id"]]].data.materials[0]
        else:
            finish = mats[0] if ball else rng.choice(mats[1:])
        data.materials.append(finish)
        return data

    def visibility(obj, f, hidden):
        for key in ("hide_render", "hide_viewport"):
            setattr(obj, key, hidden)
            obj.keyframe_insert(key, frame=f)

    for f, row in enumerate(sim["frames"], 1):
        for item in row:
            idx = item["id"]
            if idx not in objects:
                obj = bpy.data.objects.new(f"FT · Grain {idx:04}", shape(item))
                obj["sample_id"] = idx
                obj["phase"] = item["kind"]
                obj.scale = (item["r"],) * 3
                bpy.context.scene.collection.objects.link(obj)
                if item["kind"] != "ball":
                    bevel = obj.modifiers.new("Cleavage edge", "BEVEL")
                    bevel.width = 0.019
                    bevel.segments = 2
                    bevel.harden_normals = True
                    obj.modifiers.new("Weighted normals", "WEIGHTED_NORMAL")
                if f > 1:
                    visibility(obj, f - 1, True)
                visibility(obj, f, False)
                objects[idx] = obj
            obj = objects[idx]
            obj.location = (item["x"], item["y"], 0)
            obj.rotation_euler.z = item["angle"]
            obj.keyframe_insert("location", frame=f)
            obj.keyframe_insert("rotation_euler", frame=f)
    for event in sim["events"]:
        visibility(objects[event["parent"]], event["frame"], True)


def liquid(flow):
    # Cut face slightly ahead of all particles. A transparent section reveals submerged grains.
    # Coincident top/bottom positions collapse the dry cells, without an invented wave.
    mat = material(
        "Pulp",
        (0.038, 0.022, 0.011),
        (0.172, 0.156, 0.098),
        0.08,
        0.22,
        6,
        0.00045,
        0.62,
    )
    front = material(
        "Pulp section",
        (0.038, 0.044, 0.032),
        (0.126, 0.121, 0.082),
        0.04,
        0.42,
        7,
        0.00015,
        0.12,
    )
    shader = next(n for n in front.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    shader.inputs["Alpha"].default_value = 0.48

    def points(row):
        vs = []
        for x, b, y in zip(flow["x"], flow["bed"], row["surface"]):
            if y - b < 0.00001:
                y = b
            vs.extend([(x, b, 0.067), (x, y, 0.067), (x, y, -0.108)])
        return vs

    faces = []
    for i in range(0, 3 * (len(flow["x"]) - 1), 3):
        faces.extend([(i, i + 3, i + 4, i + 1), (i + 1, i + 4, i + 5, i + 2)])
    pool = mesh("FT · Shallow water", points(flow["frames"][0]), faces, mat)
    pool.data.materials.append(front)
    for f in pool.data.polygons:
        f.material_index = 1 - f.index % 2
    pool.shape_key_add(name="Basis")
    for f, row in enumerate(flow["frames"], 1):
        key = pool.shape_key_add(name=f"Water {f:03}", from_mix=False)
        for pt, xyz in zip(key.data, points(row)):
            pt.co = xyz
        for frame, value in ((f - 1, 0), (f, 1), (f + 1, 0)):
            key.value = value
            key.keyframe_insert("value", frame=frame)


def setup(sc, folder, params):
    from tools.blender_cinema import COOL, GOLD, light

    cache = json.loads((folder / "cache.json").read_text())
    sim = cache["particles"]
    assert sc.frame_end == len(sim["frames"]) == len(cache["fluid"]["frames"])
    assert sim["fps"] == cache["fluid"]["fps"] == 24
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    sc.world = bpy.data.worlds.new("FT · Mill interior")
    sc.world.color = (0.032, 0.053, 0.065)
    sc.view_settings.exposure = -0.76 + params["ev"]
    r = params["roughness"]
    steel = material(
        "Peened steel",
        (0.135, 0.165, 0.19),
        (0.52, 0.56, 0.59),
        0.84,
        0.33 + r,
        6,
        0.00032,
        0.26,
    )
    iron = material(
        "Abraded liner",
        (0.012, 0.014, 0.016),
        (0.088, 0.083, 0.075),
        0.34,
        0.68 + r,
        14,
        0.0028,
        0.015,
    )
    mats = [steel]
    for name, a, b in [
        ("Host rock", (0.024, 0.015, 0.008), (0.28, 0.158, 0.069)),
        ("Slate", (0.013, 0.019, 0.026), (0.19, 0.21, 0.23)),
        ("Gangue", (0.065, 0.052, 0.041), (0.44, 0.414, 0.366)),
        ("Green crystal", (0.007, 0.053, 0.041), (0.069, 0.184, 0.149)),
        ("Violet crystal", (0.029, 0.019, 0.024), (0.135, 0.089, 0.15)),
    ]:
        mats.append(material(name, a, b, 0.08, 0.4 + r, 6, 0.0019, 0.29))
    liner(sim, iron, steel)
    bodies(sim, mats)
    liquid(cache["fluid"])
    target = (0, -0.3, 0)
    light("FT · Slot", (-0.65, 0.38, 0.54), target, (0.86, 0.92, 1), 34, 1.27, 0.083)
    light(
        "FT · Steel", (0.86, 0.42, 0.51), target, COOL, 23 * params["rim"], 0.15, 0.83
    )
    light("FT · Ore", (-0.9, -0.38, 0.53), target, GOLD, 17, 0.16, 0.72)
    light(
        "FT · Port",
        (0, -0.88, 1.47),
        target,
        (0.67, 0.81, 1),
        12 * params["fill"],
        0.93,
        0.23,
    )
