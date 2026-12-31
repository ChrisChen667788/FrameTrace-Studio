import itertools
import math
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from frametrace.steam_stage import STAGES, expansion, path, tip, transit


def test_illustrative_three_stage_power():
    scenario = expansion()
    assert scenario["stage_kw"] == [240, 220, 200]
    assert scenario["shaft_kw"] == 660
    assert scenario["inlet_kw"] - scenario["outlet_kw"] == scenario["shaft_kw"]
    assert expansion(0.25)["shaft_kw"] == 82.5


@pytest.mark.parametrize("mass", [True, -4, 0, float("nan"), float("inf"), 1e307])
def test_steam_mass_flow_invalid(mass):
    with pytest.raises(ValueError):
        expansion(mass)


@pytest.mark.parametrize(
    "enthalpy", [(6, 4, 2), (2, 3, 1, 0.5), (8, 6, 6, 4), (5, math.nan, 4, 2)]
)
def test_steam_enthalpy_invalid(enthalpy):
    with pytest.raises(ValueError):
        expansion(1, enthalpy)


def test_projection_outside_blade_sweeps():
    for i, center in enumerate(STAGES):
        for sample in range(101):
            x = center - 0.6 + 1.2 * sample / 100
            for band in range(-3, 4):
                pos, y, z = path(x, band)
                assert pos == x and math.hypot(y, z) > tip(i) + 0.08
                assert y < 0 and z > 0


def test_no_discontinuous_wrap():
    for band in range(-3, 4):
        for n in range(-6, 8, 2):
            row = [transit(i / 95, n + 0.41 * band) for i in range(96)]
            assert all(0 < b - a < 0.07 for a, b in itertools.pairwise(row))


# Explicit private Blender input only. Run the actual file through setup, save a new
# project, reopen it, and inspect evaluated transforms rather than the input plan.
INSPECT = r"""
import math,sys,bpy
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from tools.process_turbine import setup
from tools.blender_process_shot import sample
s=bpy.context.scene
data=setup(s)
def verify(value):
    if not value:
        raise ValueError("通流段复开验证失败")
verify(data["energy"]["shaft_kw"]==660)
verify(sum(x["rotor_blades"] for x in data["rows"])==114)
file=sys.argv[-1]
bpy.ops.wm.save_as_mainfile(filepath=file,relative_remap=True)
bpy.ops.wm.open_mainfile(filepath=file,load_ui=False,use_scripts=False)
s=bpy.context.scene
verify(len(sample(s))==96)
verify(s.camera.data.dof.use_dof and s.camera.name.startswith('Steam'))
rotor=s.objects["Steam • rotor"]
moving=[o for o in s.objects if o.name.startswith("Rotor · 动叶")]
stator=[o for o in s.objects if o.name.startswith("Guide · 静叶")]
pulses=[o for o in s.objects if o.name.startswith("Steam • pulse")]
verify(len(moving)==len(stator)==3 and len(pulses)==data["tracers"]>0)
verify(all(o.parent==rotor for o in moving))
verify(all(o.hide_render for o in s.objects if o.name.startswith(("04 ", "05 ", "FT • Journal"))))
state={}
for frame in range(1,97):
    s.frame_set(frame)
    verify(abs(rotor.rotation_euler.x-math.tau*(frame-1)/240)<1e-5)
    verify(sum(o.scale.x>.5 for o in pulses)>=7)
    for obj in pulses:
        x=obj.matrix_world.translation.x
        if frame>1:
            verify(0<x-state[obj.name]<.07)
        state[obj.name]=x
    for obj in stator:
        if frame>1:
            verify(obj.matrix_world==state[obj.name])
        state[obj.name]=obj.matrix_world.copy()
print("FT_STEAM_REOPEN_PASS")
"""


@pytest.mark.skipif(
    not os.getenv("FT_STEAM_BLEND"), reason="需要受信任的本地通流段展示工程"
)
def test_steam_blender_reopen(tmp_path):
    source = Path(os.environ["FT_STEAM_BLEND"])
    assert not source.is_symlink() and source.is_file() and source.suffix == ".blend"
    binary = shutil.which("blender")
    assert binary
    script = tmp_path / "inspect_steam.py"
    script.write_text(INSPECT)
    result = subprocess.run(
        [
            binary,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            source.resolve(),
            "--python-exit-code",
            "1",
            "-P",
            script,
            "--",
            tmp_path / "stage.blend",
        ],
        check=False,
        cwd=Path(__file__).resolve().parents[2],
        timeout=180,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0 and "FT_STEAM_REOPEN_PASS" in result.stdout, (
        result.stdout + result.stderr
    )[-800:]
