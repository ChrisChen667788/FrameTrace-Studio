"""Run read-only in factory-startup Blender with --disable-autoexec."""

import json
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.fusion import CUTS, sha


def main(out):
    scene = bpy.context.scene
    rows = []
    for cut in CUTS[1:]:
        for f in range(cut - 2, cut + 2):
            scene.frame_set(f)
            v = scene.view_settings
            if v.use_curve_mapping or getattr(v, "use_white_balance", False):
                raise ValueError("额外白平衡或曲线需要单独导出")
            rows.append(
                {
                    "frame": f,
                    "camera": scene.camera.data.name,
                    "ev": v.exposure,
                    "look": v.look,
                    "view": v.view_transform,
                    "display": scene.display_settings.display_device,
                    "gamma": v.gamma,
                }
            )
    with out.open("x") as fp:
        json.dump({"blend": sha(Path(bpy.data.filepath)), "frames": rows}, fp)


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
