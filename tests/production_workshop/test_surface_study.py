import hashlib
import json
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.photo_finish import calibrate
from frametrace.surface_study import recipe
from tools.surface_study import args, plan


def reference(tmp_path):
    path = tmp_path / "nonpublic.png"
    Image.new("RGB", (64, 64), (135, 112, 93)).save(path)
    return calibrate(
        [
            {
                "file": path.name,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "source": "reference-photo",
                "regions": {"drum": [0, 0, 1, 1]},
            }
        ],
        tmp_path,
    )


def test_recipe_is_independent_and_has_no_source_paths(tmp_path):
    ref = reference(tmp_path)
    original = deepcopy(ref)
    data = recipe("drum", ref, oil=0)
    assert data["source"] == "local-photo-proxy" and data["views"] == 1
    assert data["tint"][0] > 1 > data["tint"][2]
    assert data["oil"] == 0
    assert ref == original
    assert ref["evidence"][0]["sha256"] not in json.dumps(data)
    assert "nonpublic" not in json.dumps(data)
    with pytest.raises(ValueError):
        recipe("motor", ref)


def test_art_direction_and_scale_are_separate_from_measurement(tmp_path):
    ref = reference(tmp_path)
    base = recipe("drum", ref)
    ref["materials"]["drum"].update(wear=1, variation=0.35)
    worn = recipe("drum", ref)
    assert worn["wear_threshold"] < base["wear_threshold"]
    assert worn["roughness_span"] > base["roughness_span"]
    assert worn["oil"] == base["oil"]
    mm = recipe("drum", ref, scale=1000)
    assert mm["bump_distance"] == pytest.approx(worn["bump_distance"] * 1000)
    assert mm["frequencies"] == pytest.approx([x / 1000 for x in worn["frequencies"]])
    assert len(set(worn["frequencies"])) == 3


@pytest.mark.parametrize(
    "options",
    [
        {"role": "ore"},
        {"role": "bogus"},
        {"oil": True},
        {"oil": 2},
        {"wear": -1},
        {"scale": 0},
        {"scale": float("nan")},
        {"finish": {}},
        {"finish": False},
        {"finish": []},
    ],
)
def test_bad_input(options):
    with pytest.raises(ValueError):
        recipe(**options)


def test_no_implicit_reference(tmp_path):
    hints = recipe()
    assert hints["source"] == "procedural" and hints["views"] == 0
    assert hints["tint"] == [1, 1, 1]
    path = tmp_path / "appearance.json"
    path.write_text(json.dumps(reference(tmp_path)))
    roles, source, options = plan(
        args(["out", "--role", "drum", "--finish", str(path)])
    )
    assert roles == ["drum"] and source["materials"]["drum"]["views"] == 1
    assert options == {"wear": 0.5, "oil": 0.48}
    with pytest.raises(ValueError):
        plan(args(["out", "--finish", str(path)]))
    with pytest.raises(ValueError):
        plan(args(["out", "--role", "motor", "--role", "motor"]))
    alias = tmp_path / "alias"
    alias.symlink_to(path)
    with pytest.raises(ValueError):
        plan(args(["out", "--role", "drum", "--finish", str(alias)]))
    path.write_text('{"scope":"one","scope":"two"}')
    with pytest.raises(ValueError):
        plan(args(["out", "--role", "drum", "--finish", str(path)]))
