"""Offline V301 surface swap. Load the installed inspector, never an archived script."""

from __future__ import annotations

import hashlib
import json
import runpy
import sys
from pathlib import Path

import bpy

inspector = runpy.run_path(str(Path(__file__).with_name("blend_worker.py")))
require = inspector["require"]


def upstream(node, socket, kind, output):
    links = node.inputs[socket].links
    require(len(links) == 1, "Missing or ambiguous material input")
    link = links[0]
    require(
        not link.is_muted
        and link.is_valid
        and not link.from_node.mute
        and link.from_node.type == kind
        and link.from_socket.identifier == output,
        "Unexpected surface link",
    )
    return link.from_node


def surface(scene):
    face = bpy.data.materials.get("Face")
    require(
        face
        and face.node_tree
        and any(
            o.type == "MESH" and face.name in o.data.materials for o in scene.objects
        ),
        "Missing Face material",
    )
    outputs = [
        node
        for node in face.node_tree.nodes
        if node.type == "OUTPUT_MATERIAL" and node.is_active_output
    ]
    require(len(outputs) == 1, "Expected one active surface output")
    bsdf = upstream(outputs[0], "Surface", "BSDF_PRINCIPLED", "BSDF")
    tex = upstream(bsdf, "Base Color", "TEX_IMAGE", "Color")
    upstream(tex, "Vector", "TEX_COORD", "Generated")
    im = tex.image
    require(
        im
        and im.name == "surface.png"
        and im.filepath == "//surface.png"
        and im.source == "FILE"
        and im.users == 1
        and im.packed_file,
        "Missing or shared surface image",
    )
    return im


def main(job):
    source = Path(job["source"])
    target = Path(job["target"])
    report = Path(job["report"])
    require(
        job["mode"] == "retexture"
        and job["texture"] == "surface.png"
        and source == Path.cwd() / "input.blend"
        and not source.is_symlink()
        and target == Path.cwd() / "output.blend"
        and not target.exists()
        and not target.is_symlink()
        and report == Path.cwd() / "report.json",
        "Invalid texture job",
    )
    path = inspector["staged_asset"](source, job["texture"], {".png"})
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    require(
        len(bpy.data.scenes) == 1 and not inspector["sources"](source)["external"],
        "Incomplete scene",
    )
    image = surface(scene)
    require(
        hashlib.sha256(image.packed_file.data).hexdigest() == job["old_sha256"],
        "Packed source image differs from the verified attachment",
    )
    # Drop the packed copy without writing it over the staged replacement.
    image.unpack(method="REMOVE")
    image.reload()
    require(tuple(image.size) == tuple(job["size"]), "Failed to decode image")
    image.pack()
    require(
        image.packed_file and image.packed_file.data == path.read_bytes(),
        "Packed replacement differs from input",
    )
    assets = inspector["sources"](source, pack=True)
    result = inspector["inspect"](scene, assets)
    inspector["clear_browser_paths"]()
    require(
        "FINISHED"
        in bpy.ops.wm.save_as_mainfile(
            filepath=str(target), compress=True, relative_remap=False
        ),
        "Save failed",
    )
    with report.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[sys.argv.index("--") + 1]).read_bytes()))
