"""Blender-only offline worker for trusted, locally generated V301 scenes.

The caller supplies a fresh working directory. Never point Blender at an
uploaded .blend: automatic script execution is disabled, not a sandbox.
"""

from __future__ import annotations

import hashlib
import json
import sys
from array import array
from pathlib import Path

import bpy


def require(ok, why):
    if not ok:
        raise ValueError(why)


def local(source, raw):
    """Resolve only explicit regular files within the staged source tree."""
    path = Path(bpy.path.abspath(raw))
    root = source.parent
    if not path.is_absolute() or not path.is_relative_to(root):
        return None
    parts = path.relative_to(root).parts
    if ".." in parts or any(
        p.is_symlink() for p in path.parents if p != root and p.is_relative_to(root)
    ):
        return None
    return None if path.is_symlink() else path


def path_id(source, raw):
    path = local(source, raw)
    if path is not None:
        return path.relative_to(source.parent).as_posix()
    return "outside-" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def sources(source, pack=False):
    data = bpy.data
    require(
        not (
            data.texts
            or data.libraries
            or data.movieclips
            or data.sounds
            or data.volumes
            or data.cache_files
        ),
        "Unsupported script, library or media dependency",
    )
    embedded = []
    hashes = {}
    for category, items in (("font", data.fonts), ("image", data.images)):
        for item in items:
            key = category + ":" + item.name
            if item.filepath == "<builtin>" and category == "font":
                embedded.append(key)
                continue
            if category == "image":
                require(item.source == "FILE", "Unsupported image source")
            if not item.packed_file and pack:
                path = local(source, item.filepath)
                require(
                    path and path.is_file() and 0 < path.stat().st_size <= 32 * 1024**2,
                    "Missing or unapproved font or image",
                )
                item.filepath = "//" + path.relative_to(source.parent).as_posix()
                item.pack()
                require(
                    item.packed_file and item.packed_file.data == path.read_bytes(),
                    "Packed resource differs from source",
                )
            if item.packed_file:
                if category == "image":
                    # Blender stores a second, independent file path per packed tile.
                    require(
                        len(item.packed_files) == 1, "Expected a single packed image"
                    )
                    tile = item.packed_files[0]
                    if pack:
                        tile.filepath = item.filepath
                    require(
                        tile.filepath == item.filepath, "Packed image path mismatch"
                    )
                require(
                    item.filepath.startswith("//") and local(source, item.filepath),
                    "Packed path escapes the scene directory",
                )
                embedded.append(key)
                hashes[key] = hashlib.sha256(item.packed_file.data).hexdigest()
    external = sorted(
        {
            path_id(source, p)
            for p in bpy.utils.blend_paths(absolute=False, packed=False)
            if p
        }
    )
    weak = set()
    for item in data.user_map():
        if item.library_weak_reference:
            weak.add(path_id(source, item.library_weak_reference.filepath))
        anim = getattr(item, "animation_data", None)
        require(not anim or not anim.drivers, "Animation drivers are not permitted")
    return {
        "embedded": sorted(embedded),
        "packed_sha256": hashes,
        "external": external,
        "weak": sorted(weak),
    }


def sample_frames(scene):
    n = scene.frame_end - scene.frame_start + 1
    require(8 <= n <= 288, "Use a V301 track of 8 to 288 frames")
    return [scene.frame_start + round(i * (n - 1) / 7) for i in range(8)]


def camera_name(i):
    return f"FT_CAM_{i:02d}"


def staged_asset(source, name, suffixes):
    if not name:
        return None
    require(
        type(name) is str
        and Path(name).name == name
        and Path(name).suffix.lower() in suffixes,
        "Invalid staged asset name",
    )
    path = source.parent / name
    require(
        not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= 32 * 1024**2,
        "Missing or oversized staged asset",
    )
    return path


def apply_texture(scene, path):
    primary = bpy.data.materials.get("Face")
    require(
        primary
        and any(
            o.type == "MESH" and primary.name in o.data.materials for o in scene.objects
        ),
        "V301 face material is missing",
    )
    tree = primary.node_tree
    bsdf = next(node for node in tree.nodes if node.type == "BSDF_PRINCIPLED")
    tex = tree.nodes.new("ShaderNodeTexImage")
    tex.image = bpy.data.images.load(str(path), check_existing=False)
    coords = next(node for node in tree.nodes if node.type == "TEX_COORD")
    tree.links.new(coords.outputs["Generated"], tex.inputs["Vector"])
    tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])


def clear_browser_paths():
    # A saved Shading workspace can carry the creator's absolute home directory.
    for screen in bpy.data.screens:
        for area in screen.areas:
            for space in area.spaces:
                if space.type == "FILE_BROWSER" and space.params:
                    space.params.directory = b"//"


def build(scene, label, font):
    camera = scene.camera
    require(
        "FT_LABEL" not in bpy.data.objects
        and not any(obj.name.startswith("FT_CAM_") for obj in bpy.data.objects),
        "Expected an unmodified V301 scene",
    )
    for i, frame in enumerate(sample_frames(scene), 1):
        scene.frame_set(frame)
        data = camera.data.copy()
        data.animation_data_clear()
        data.name = camera_name(i)
        data.lens = camera.data.lens
        data.dof.focus_distance = camera.data.dof.focus_distance
        obj = bpy.data.objects.new(camera_name(i), data)
        obj.matrix_world = camera.matrix_world
        obj["ft_frame"] = frame
        scene.collection.objects.link(obj)
    scene.frame_set(scene.frame_start)
    # Anchor the editable slate to the existing animated rail. At each sampled
    # frame it is also in the matching static camera's lower left safe area.
    text = bpy.data.curves.new("FT_LABEL", type="FONT")
    if font:
        text.font = bpy.data.fonts.load(str(font))
    text.body = label
    text.align_y = "TOP"
    text.overflow = "SCALE"
    depth = camera.data.clip_start * 3
    width = depth * camera.data.sensor_width / camera.data.lens
    height = width * scene.render.resolution_y / scene.render.resolution_x
    text.size = height * 0.049
    text.text_boxes[0].width = width * 0.88
    text.text_boxes[0].height = height * 0.075
    obj = bpy.data.objects.new("FT_LABEL", text)
    scene.collection.objects.link(obj)
    obj.parent = camera
    obj.location = (-width * 0.445, -height * 0.372, -depth)
    for k in (
        "visible_shadow",
        "visible_diffuse",
        "visible_glossy",
        "visible_transmission",
        "visible_volume_scatter",
    ):
        setattr(obj, k, False)
    material = bpy.data.materials.new("FT_LABEL")
    if not material.node_tree:
        material.use_nodes = True
    shader = material.node_tree
    shader.nodes.clear()
    emit = shader.nodes.new("ShaderNodeEmission")
    shader.links.new(
        emit.outputs[0], shader.nodes.new("ShaderNodeOutputMaterial").inputs["Surface"]
    )
    text.materials.append(material)


def pose(scene, camera):
    deps = bpy.context.evaluated_depsgraph_get()
    obj = camera.evaluated_get(deps)
    render = scene.render
    projection = obj.calc_matrix_camera(
        deps,
        x=render.resolution_x,
        y=render.resolution_y,
        scale_x=render.pixel_aspect_x,
        scale_y=render.pixel_aspect_y,
    )
    return {
        "matrix": [list(row) for row in obj.matrix_world],
        "lens": obj.data.lens,
        "projection": [list(row) for row in projection],
    }


def label_visible(scene, camera):
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    deps = bpy.context.evaluated_depsgraph_get()
    obj = scene.objects["FT_LABEL"].evaluated_get(deps)
    require(not obj.hide_render and obj.visible_camera, "Hidden slate")
    corners = [
        world_to_camera_view(scene, camera, obj.matrix_world @ Vector(corner))
        for corner in obj.bound_box
    ]
    require(
        all(
            0.01 < x < 0.99
            and 0.01 < y < 0.99
            and camera.data.clip_start < z < camera.data.clip_end
            for x, y, z in corners
        )
        and max(p.y for p in corners) - min(p.y for p in corners) > 1e-5,
        "Slate outside frame or empty",
    )


def cameras(scene):
    first = scene.frame_current
    records = []
    for i, frame in enumerate(sample_frames(scene), 1):
        obj = scene.objects.get(camera_name(i))
        require(
            obj
            and obj.type == "CAMERA"
            and obj.get("ft_frame") == frame
            and obj.parent is None
            and not obj.constraints
            and not obj.animation_data
            and not obj.data.animation_data,
            "Missing or non-static handoff camera",
        )
        scene.frame_set(frame)
        expected = pose(scene, scene.camera)
        actual = pose(scene, obj)
        require(
            abs(expected["lens"] - actual["lens"]) <= 1e-5
            and all(
                abs(a - b) <= 1e-5
                for key in ("matrix", "projection")
                for row, other in zip(expected[key], actual[key])
                for a, b in zip(row, other)
            ),
            "Static camera differs from source pose",
        )
        label_visible(scene, obj)
        records.append({"name": obj.name, "frame": frame, **actual})
    scene.frame_set(first)
    require(
        len(
            {
                tuple(round(x, 6) for row in rec["matrix"] for x in row)
                for rec in records
            }
        )
        == 8,
        "Eight distinct poses are required",
    )
    return records


def mesh_digest(obj):
    h = hashlib.sha256()
    mesh = obj.data
    for data, field, code, n in [
        (mesh.vertices, "co", "f", 3),
        (mesh.loops, "vertex_index", "i", 1),
        (mesh.polygons, "loop_total", "i", 1),
        (mesh.polygons, "material_index", "i", 1),
    ]:
        values = array(code, [0]) * (n * len(data))
        data.foreach_get(field, values)
        h.update(values.tobytes())
    return h.hexdigest()


def digest(payload):
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def material_digest(material):
    """V301 procedural shader topology and numeric socket settings."""
    tree = material.node_tree
    entries = []
    for node in tree.nodes:
        fields = []
        for port in node.inputs:
            val = getattr(port, "default_value", None)
            if isinstance(val, (str, int, float)):
                value = val
            elif hasattr(val, "name"):
                value = val.name
            elif val is not None:
                value = list(val)
            else:
                continue
            fields.append((port.identifier, value))
        image = getattr(node, "image", None)
        entries.append(
            (
                node.name,
                node.bl_idname,
                fields,
                getattr(node, "operation", None),
                image.name if image else None,
            )
        )
    links = sorted(
        (
            l.from_node.name,
            l.from_socket.identifier,
            l.to_node.name,
            l.to_socket.identifier,
        )
        for l in tree.links
    )
    return digest([sorted(entries), links])


def inspect(scene, assets):
    obj = scene.objects.get("FT_LABEL")
    require(
        obj and obj.type == "FONT" and obj.parent == scene.camera and obj.data.body,
        "Missing slate",
    )
    model = {
        o.name: {
            "sha256": mesh_digest(o),
            "matrix": [list(row) for row in o.matrix_world],
            "materials": [m.name for m in o.data.materials],
        }
        for o in scene.objects
        if o.type == "MESH"
    }
    lamps = {
        o.name: {
            "energy": o.data.energy,
            "colour": list(o.data.color),
            "matrix": [list(row) for row in o.matrix_world],
        }
        for o in scene.objects
        if o.type == "LIGHT"
    }
    require(
        len(model) >= 2 and len(lamps) >= 6 and len(bpy.data.materials) >= 3,
        "Incomplete V301 studio",
    )
    static = cameras(scene)
    start = scene.frame_current
    track = []
    for f in range(scene.frame_start, scene.frame_end + 1):
        scene.frame_set(f)
        track.append(pose(scene, scene.camera))
    scene.frame_set(start)
    return {
        "blender": bpy.app.version_string,
        "label": obj.data.body,
        "label_font": obj.data.font.name,
        "cameras": static,
        "materials": sorted(o.name for o in bpy.data.materials),
        "material_sha256": {o.name: material_digest(o) for o in bpy.data.materials},
        "fonts": sorted(o.name for o in bpy.data.fonts),
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "rail_sha256": digest(track),
        "lamps": lamps,
        "meshes": model,
        **assets,
    }


def main(job):
    mode = job["mode"]
    require(mode in ("build", "inspect", "edit"), "Invalid job")
    source = Path(job["source"])
    report = Path(job["report"])
    require(
        source.is_absolute()
        and source.is_file()
        and not source.is_symlink()
        and source.suffix == ".blend",
        "Expected staged local .blend",
    )
    require(
        report.is_absolute() and not report.exists() and not report.is_symlink(),
        "Expected new report",
    )
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    require(
        len(bpy.data.scenes) == 1
        and scene.camera
        and scene.camera.animation_data
        and scene.camera.animation_data.action,
        "Missing V301 animated camera",
    )
    assets = sources(source, pack=mode == "build")
    if mode != "inspect":
        require(not assets["external"], "Unresolved resources")
        target = Path(job["target"])
        require(
            target.is_absolute()
            and target.suffix == ".blend"
            and not target.exists()
            and not target.is_symlink(),
            "Expected new target",
        )
        label = job["label"]
        require(
            type(label) is str
            and label.strip()
            and label.isprintable()
            and len(label) <= 128,
            "Invalid label",
        )
        if mode == "build":
            font = staged_asset(source, job.get("font"), {".ttf", ".otf"})
            texture = staged_asset(source, job.get("texture"), {".png"})
            if texture:
                apply_texture(scene, texture)
            build(scene, label, font)
            assets = sources(source, pack=True)
        else:
            scene.objects["FT_LABEL"].data.body = label
        require(not assets["external"], "Unresolved resources")
    result = inspect(scene, assets)
    if mode != "inspect":
        clear_browser_paths()
        require(
            "FINISHED"
            in bpy.ops.wm.save_as_mainfile(
                filepath=str(target), compress=True, relative_remap=False
            ),
            "Save failed",
        )
    with report.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, allow_nan=False, indent=2)


if __name__ == "__main__":
    main(
        json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_text(encoding="utf-8"))
    )
