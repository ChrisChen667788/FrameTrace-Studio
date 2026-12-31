"""Export anonymised inventory from an already opened, trusted Blender file.

blender -b --factory-startup --disable-autoexec trusted.blend \
  --python-exit-code 1 --python blend_manifest.py -- inventory.json
"""

import hashlib
import json
import sys
from pathlib import Path


def inventory():
    import bpy

    settings = bpy.context.scene.unit_settings
    links = bpy.utils.blend_paths(absolute=False, packed=False, local=False)
    drivers = 0
    for collection in bpy.data.bl_rna.properties:
        if collection.type != "COLLECTION":
            continue
        for block in getattr(bpy.data, collection.identifier):
            anim = getattr(block, "animation_data", None)
            if anim:
                drivers += len(anim.drivers)
    return {
        "schema": "ft-blend-inventory/1",
        "system": settings.system,
        "scale": settings.scale_length,
        "references": sorted(
            {hashlib.sha256(t.encode()).hexdigest() for t in links if t}
        ),
        "scripts": len(bpy.data.texts),
        "drivers": drivers,
    }


if __name__ == "__main__":
    path = Path(sys.argv[sys.argv.index("--") + 1])
    with path.open("x", encoding="utf8") as out:
        json.dump(inventory(), out)
