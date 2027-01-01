"""Reframe the impact camera around the simulated cluster, preserving the six shot timeline."""

import json
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.fusion import moment
from tools.blender_fusion import camera, flatten
from tools.blender_fusion_project import build


def bake(dest):
    folder = dest / "work/preview"
    rows = json.loads((folder / "reproject.json").read_bytes())
    shot = rows[720:960]
    centers = [
        sum((Vector(t[:3]) for t in r["particles"][24:28]), Vector()) * 0.25
        for r in shot
    ]
    for i, row in enumerate(shot):
        k, u, _ = moment(row["frame"])
        _, _, lens, stop = camera(k, u, row["particles"])
        # Keep the dolly above the cut liner as the charge descends. Smooth only
        # the aim point, never the simulation samples or an adjacent shot.
        aim = [
            (centers[m], 7 - abs(i - m))
            for m in range(max(0, i - 6), min(len(shot), i + 7))
        ]
        target = sum((p * w for p, w in aim), Vector()) / sum(w for _, w in aim)
        j = u * u * (3 - 2 * u)
        eye = Vector((target.x - 0.87 + 0.5 * j, 2.87 - 0.23 * j, 4.27 + 0.22 * j))
        lens *= 1.14
        direction = Vector(target) - Vector(eye)
        row.update(
            camera=flatten(
                Matrix.LocRotScale(eye, direction.to_track_quat("-Z", "Y"), None)
            ),
            lens=lens,
            distance=direction.length,
            target=list(target),
            fstop=stop,
        )
    with (folder / "frames.json").open("x") as f:
        json.dump(rows, f, separators=(",", ":"), allow_nan=False)
    scene = bpy.context.scene
    scene["ft_fluid"] = "SPH 粒子自由表面；显式双向冲量。外包络仅显示。"
    build(scene, dest, rows)


if __name__ == "__main__":
    bake(Path(sys.argv[-1]))
