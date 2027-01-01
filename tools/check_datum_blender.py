"""Opt-in Cycles round trip for X209. Only renders a generated local panel fixture.

Run with python -m tools.check_datum_blender --out <new directory>.
The Blender subprocess uses no project imports and reads only our generated GLB.
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import zipfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

# Independent camera poses (right, up). Units in the fixture are millimetres.
POSES = {
    "front": ((1, 0, 0), (0, 0, 1)),
    "back": ((-1, 0, 0), (0, 0, 1)),
    "right": ((0, 1, 0), (0, 0, 1)),
    "left": ((0, -1, 0), (0, 0, 1)),
    "top": ((1, 0, 0), (0, 1, 0)),
    "bottom": ((1, 0, 0), (0, -1, 0)),
}


def render(path):
    import bpy
    from mathutils import Matrix, Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=str(path / "part.glb"))
    # Undo Blender's glTF Y-up conversion. N034 uses raw engineering XYZ in metres.
    vertices = []
    for obj in scene.objects:
        if obj.type == "MESH":
            for v in obj.data.vertices:
                x, y, z = obj.matrix_world @ v.co
                vertices.append((x * 1000, z * 1000, -y * 1000))
            obj.hide_render = True
    bounds = [(min(c), max(c)) for c in zip(*vertices)]
    if len(bounds) != 3 or any(
        abs(hi - lo - w) > 0.001 for (lo, hi), w in zip(bounds, (160, 100, 6))
    ):
        raise ValueError(f"GLB orientation or units changed: {bounds}")
    fractions = [(0, 0, 0), (1, 0.25, 0.5), (0.5, 1, 0.25), (0.25, 0.5, 1)]
    points = [
        Vector([lo + (hi - lo) * t for (lo, hi), t in zip(bounds, f)])
        for f in fractions
    ]
    (path / "blender.json").write_text(
        json.dumps(
            {
                "version": bpy.app.version_string,
                "vertices": len(vertices),
                "bounds": bounds,
                "anchors": [list(p) for p in points],
            },
            indent=2,
        )
    )
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.device = "CPU"
    scene.cycles.use_denoising = False
    scene.cycles.filter_width = 0.01
    scene.world = bpy.data.worlds.new("Black")
    if bpy.app.version < (5, 0, 0):
        scene.world.use_nodes = True
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0
    scene.view_settings.view_transform = "Raw"
    scene.render.dither_intensity = 0
    scene.render.resolution_x = 1025
    scene.render.resolution_y = 769
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    bpy.ops.object.camera_add()
    cam = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 1025 / 4
    cam.data.clip_end = 1000
    scene.camera = cam
    markers = []
    for rgb in [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0)]:
        bpy.ops.mesh.primitive_plane_add(size=1.25)
        marker = bpy.context.object
        mat = bpy.data.materials.new("ID")
        if bpy.app.version < (5, 0, 0):
            mat.use_nodes = True
        nodes = mat.node_tree.nodes
        emit = nodes.new("ShaderNodeEmission")
        emit.inputs["Color"].default_value = (*rgb, 1)
        mat.node_tree.links.new(
            emit.outputs[0], nodes["Material Output"].inputs["Surface"]
        )
        marker.data.materials.append(mat)
        markers.append(marker)
    for mode in ["original", "offset", "mirrored", "scaled"]:
        (path / mode).mkdir()
        for name, (right, up) in POSES.items():
            normal = Vector(right).cross(Vector(up))
            basis = Matrix((right, up, normal)).transposed().to_4x4()
            cam.matrix_world = Matrix.Translation(300 * normal) @ basis
            for i, (marker, pt) in enumerate(zip(markers, points)):
                loc = pt.copy()
                if mode == "mirrored":
                    loc.x = -loc.x
                if mode == "scaled":
                    loc.x *= 1.05
                if mode == "offset":
                    if i == 1:
                        loc.x += 0.5
                    if i == 3:
                        loc.z -= 0.5
                marker.matrix_world = Matrix.Translation(loc) @ basis
            scene.render.filepath = str(path / mode / (name + ".png"))
            bpy.ops.render.render(write_still=True)


def observations(folder, doc):
    from PIL import Image

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("measurements.json", json.dumps(doc))
        for view in POSES:
            # Strip PNG metadata only. No colour conversion, threshold or re-centring.
            name = view + ".png"
            png = io.BytesIO()
            with Image.open(folder / name) as img:
                if img.mode != "RGB":
                    raise ValueError(img.mode)
                Image.frombytes("RGB", img.size, img.tobytes()).save(png, "PNG")
            archive.writestr(name, png.getvalue())
    return buffer.getvalue()


def check():
    from frametrace.geometry_next import six_views
    from frametrace.geometry_next.datum_geometry import TREE
    from frametrace.production import defaults
    from frametrace.projects import sample
    from frametrace.studio_ops import n033, n034, n035, x209

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--blender", default="blender")
    args = parser.parse_args()
    root = args.out.resolve()
    root.mkdir(parents=True, exist_ok=False)
    history = {}
    ctx = SimpleNamespace(
        pid="0" * 32,
        v=1,
        project=sample("flange"),
        latest=history.get,
        out=root,
        file=lambda op, name: root / name,
    )
    for op, module in [("n033", n033), ("n034", n034), ("n035", n035)]:
        opts = deepcopy(defaults(module.SPEC))
        if op == "n033":
            opts["family"] = "panel"
        history[op] = module.run(ctx, opts)
    data = {"mode": six_views.MODE, "geometry": TREE, "tol": 0.001, "pixels": 0.5}
    x209.run(ctx, data)
    doc = json.loads((root / "view-template.json").read_bytes())
    doc["drawing_id"] = "SYNTHETIC/PANEL"
    doc["limits_mm"] = dict.fromkeys(doc["limits_mm"], 0.05)
    doc["views"] = {
        name: {"origin_mm": [0, 0, 0], "center_px": [512, 384], "px_per_mm": 4}
        for name in POSES
    }
    with (root / "renderer.log").open("w") as log:
        subprocess.run(
            [
                args.blender,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--offline-mode",
                "--threads",
                "1",
                "--python-exit-code",
                "1",
                "--python",
                str(Path(__file__).resolve()),
                "--",
                str(root),
            ],
            check=True,
            timeout=240,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    anchors = json.loads((root / "blender.json").read_text())["anchors"]
    for mode in ["original", "offset", "mirrored", "scaled"]:
        ctx.out = root / mode
        raw = observations(ctx.out, doc)
        x209.run(ctx, dict(data, observed=raw))
        out = json.loads((ctx.out / "datum-audit.json").read_bytes())
        errors = {
            (r["view"], r["point"])
            for r in out["projections"]
            if r["exceeded"] or r["camera_exceeded"]
        }
        expected = set()
        if mode == "offset":
            expected = {(name, "B") for name in ("front", "back", "top", "bottom")} | {
                (name, "D") for name in ("front", "back", "left", "right")
            }
        if mode in ("mirrored", "scaled"):
            expected = {
                (name, point)
                for name in ("front", "back", "top", "bottom")
                for point in "ABCD"
                if abs(anchors["ABCD".index(point)][0]) > 0.01
            }
        readback = out["pixel_readback"]
        if (
            readback["inconsistent_axes"]
            or readback["mirror_suspected"] != (mode == "mirrored")
            or errors != expected
            or out["failed_dimensions"]
            or out["state"] != ("blocked" if expected else "review")
            or out["manufacturing_approved"]
        ):
            raise ValueError(f"Unexpected result {mode}: {errors}, {out['issues']}")
        print(mode, out["state"], len(errors), "of 24, max px", out["max_error_px"])


if __name__ == "__main__":
    if "bpy" in sys.modules and "--" in sys.argv:
        render(Path(sys.argv[-1]))
    else:
        check()
