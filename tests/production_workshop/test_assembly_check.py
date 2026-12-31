"""Independent rigid assembly re-open checks, including a Blender negative control."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tools.blender_assembly_check import validate


def manifest():
    return {
        "frames": 96,
        "fps": 24,
        "rig": {
            "fixed": ["mount"],
            "rotors": [
                {"name": "spindle", "axis": "Y", "rpm": -30, "parts": ["wheel"]}
            ],
        },
        "motion": [
            {
                "frame": i,
                "position": [i * 0.01, -3, 1],
                "target": [0, 0, 0],
                "lens": 48.0,
            }
            for i in range(1, 97)
        ],
    }


@pytest.mark.parametrize(
    "key,bad",
    [
        ("name", "mount"),
        ("parts", []),
        ("parts", ["mount"]),
        ("parts", ["wheel", "wheel"]),
        ("axis", "y"),
        ("rpm", 0),
        ("rpm", float("nan")),
        ("rpm", -720),
        ("rpm", True),
    ],
)
def test_disjoint_and_sampled_rigs(key, bad):
    data = manifest()
    assert validate(data) == {"spindle", "mount", "wheel"}
    data["rig"]["rotors"][0][key] = bad
    with pytest.raises(ValueError):
        validate(data)


@pytest.mark.parametrize(
    "key,bad",
    [("position", [0, 0, 0]), ("frame", 2), ("lens", float("inf")), ("target", [1, 2])],
)
def test_reject_invalid_poses(key, bad):
    data = manifest()
    data["motion"][0][key] = bad
    with pytest.raises(ValueError):
        validate(data)


def test_external_gears():
    data = manifest()
    rig = data["rig"]
    rig["rotors"].append(
        {"name": "driver", "axis": "Y", "rpm": 60, "parts": ["pinion"]}
    )
    rig["gear_teeth"] = [40, 20]
    validate(data)
    rig["rotors"][1]["rpm"] = -60
    with pytest.raises(ValueError, match="转速比"):
        validate(data)


BUILD = r"""
import bpy
import math
import json
import hashlib
import sys
from pathlib import Path
from mathutils import Vector
root=Path(sys.argv[-1])
data=json.loads((root/"plan.json").read_bytes())
scene=bpy.context.scene
scene.frame_start=1
scene.frame_end=96
scene.render.fps=24
cam=scene.camera
cam.data.lens=48
mount=bpy.data.objects["Cube"]
mount.name="mount"
bpy.ops.object.empty_add(type="PLAIN_AXES", location=(0,2,0))
shaft=bpy.context.object
shaft.name="spindle"
shaft.rotation_euler.z=0.6
bpy.ops.mesh.primitive_cube_add(size=.2, location=(1,0,0))
part=bpy.context.object
part.name="wheel"
part.parent=shaft
for p in data["motion"]:
    k=p["frame"]
    cam.location=p["position"]
    cam.rotation_euler=(Vector(p["target"])-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.keyframe_insert("location",frame=k)
    cam.keyframe_insert("rotation_euler",frame=k)
    shaft.rotation_euler.y=-math.pi*(k-1)/24
    shaft.keyframe_insert("rotation_euler",frame=k)
for mode in ("good","slip","fixed"):
    dst=root/mode
    dst.mkdir()
    part.animation_data_clear()
    if mode!="good":
        obj=part if mode=="slip" else mount
        for k in (1,40,41,42,96):
            obj.location.z=float(k==41)
            obj.keyframe_insert("location",frame=k)
    project=dst/"scene.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(project))
    data["blend_sha256"]=hashlib.sha256(project.read_bytes()).hexdigest()
    (dst/"assembly.json").write_text(json.dumps(data))
"""


@pytest.mark.skipif(
    os.getenv("FT_BLENDER_SCENE_TEST") != "1", reason="opt-in native assembly test"
)
def test_blender_round_trip_and_tamper(tmp_path):
    plan = manifest()
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    builder = tmp_path / "fixture.py"
    builder.write_text(BUILD)
    verifier = Path(__file__).resolve().parents[2] / "tools/blender_assembly_check.py"
    prefix = [
        "blender",
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--python-exit-code",
        "1",
        "-P",
    ]

    def run(script, folder):
        return subprocess.run(
            [*prefix, script, "--", folder],
            check=False,
            capture_output=True,
            text=True,
            timeout=90,
        )

    result = run(builder, tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr
    good = tmp_path / "good"
    result = run(verifier, good)
    assert result.returncode == 0, result.stdout + result.stderr
    check = json.loads((good / "check.json").read_bytes())
    assert check["frames"] == 96 and check["rotors"][0]["max_phase_error_deg"] < 0.01
    assert check["rotors"][0]["measured_rpm"] == pytest.approx(-30)
    assert check["camera"]["travel"] == pytest.approx(0.95)
    for folder, issue in [("slip", "随动件"), ("fixed", "固定件")]:
        result = run(verifier, tmp_path / folder)
        assert result.returncode and issue in result.stdout + result.stderr
        assert not (tmp_path / folder / "check.json").exists()
    for i, reason in enumerate(["转轴", "摄影机", "摘要"]):
        wrong = tmp_path / str(i)
        wrong.mkdir()
        shutil.copyfile(good / "scene.blend", wrong / "scene.blend")
        data = json.loads((good / "assembly.json").read_bytes())
        if i == 0:
            data["rig"]["rotors"][0]["rpm"] = 30
        elif i == 1:
            data["motion"][40]["lens"] = 52
        else:
            data["blend_sha256"] = "0" * 64
        (wrong / "assembly.json").write_text(json.dumps(data))
        res = run(verifier, wrong)
        assert res.returncode and reason in res.stdout + res.stderr
        assert not (wrong / "check.json").exists()
