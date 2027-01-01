"""Real background Blender geometry, no renderer. The local fixture is not sign-off."""

import json
import shutil
import subprocess

import pytest
from PIL import Image

from frametrace.media_next import examples, run
from frametrace.media_next.examples import b64
from frametrace.media_next.rig import bake
from frametrace.media_next.visual import layer_task
from frametrace.power_review.common import binary, pixels, png

SCENE = """
import bpy,sys
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add()
bpy.context.object.name='subject'
bpy.ops.mesh.primitive_cube_add()
obj=bpy.context.object
obj.name='glass'
obj.scale=(0.08,0.9,0.1)
material=bpy.data.materials.new('window')
material.diffuse_color=(0.6,0.6,0.6,0.3)
obj.data.materials.append(material)
for frame,x in [(1,4),(11,4),(12,0.6),(24,0.6),(25,4)]:
    obj.location=(x,0,3)
    obj.keyframe_insert(data_path='location',frame=frame)
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])
"""


@pytest.mark.skipif(not shutil.which("blender"), reason="需要本地 Blender")
def test_off_axis_motion_without_center_hit(tmp_path):
    src = tmp_path / "source.blend"
    subprocess.run(
        [
            "blender",
            "--background",
            "--factory-startup",
            "--disable-autoexec",
            "--offline-mode",
            "-noaudio",
            "--python-exit-code",
            "3",
            "--python-expr",
            SCENE,
            "--",
            str(src),
        ],
        check=True,
        timeout=60,
    )
    plan = examples()[61]
    for s in plan["shots"]:
        s["curve"].update(x=[160] * 4, y=[90] * 4)
        s["landing"].update(x=160, y=90)
    spec = {
        "plan": plan,
        "resolution": [320, 180],
        "subject_object": "subject",
        "anchor": [0, 0, 0],
        "world": [0.5] * 3,
        "offsets": {s["id"]: [[0, 0, 10]] * 4 for s in plan["shots"]},
    }
    result = bake(src, spec, tmp_path / "rig")
    rows = json.loads((tmp_path / "rig" / "measurements.json").read_bytes())
    assert len(rows) == 48 and all(not r["occluder"] for r in rows)
    assert result["silhouette"]["covered_frames"] == list(range(12, 25))
    assert result["issues"] == list(range(12, 25))
    assert all(
        r["silhouette"]["objects"]["glass"]["material_review"] for r in rows[11:24]
    )
    assert result["state"] == "blocked" and not result["independent_acceptance"]


@pytest.mark.parametrize(
    "alpha,region",
    [(0, "background"), (1, "edge"), (128, "edge"), (254, "edge"), (255, "opaque")],
)
def test_one_code_edge_delta_even_when_reverted(alpha, region):
    spec = examples()[62]
    mask = Image.new("L", (48, 27))
    mask.paste(255, (6, 6, 16, 19))
    mask.putpixel((7, 7), alpha)
    spec["mask"] = b64(png(mask))
    key = layer_task(spec, pixels(binary(spec["base"])))[0]
    for c in spec["candidates"]:
        c["task"] = key
    one = spec["candidates"][0]
    im = pixels(binary(one["image"]))
    im.putpixel((7, 7), (54, 195, 146))
    one["image"] = b64(png(im))
    result = run(62, spec)
    changed = result["candidate_changes"][one["id"]][region]
    assert (result["state"] == "blocked") == bool(alpha)
    if alpha:
        assert result["active"] == "base" and not result["protected_changed"]
        assert changed["peak"] == 1 and changed["pixels"] == 1
        assert list(changed["bounds"]) == [7, 7, 8, 8]
    else:
        assert changed["bounds"][0] == 7
