"""Only a calibrated physical handoff could assess real equipment. Here verify identity and scope."""

from copy import deepcopy

import pytest

from frametrace import cg_phase_assembly as a
from frametrace.cg_fluid import Case, simulate
from frametrace.cg_phase import FRICTION, experiment


def test_alias_and_metric_bindings():
    names = {"Grain 00": "石料_甲", "Flow 04": "内循环 04"}
    doc = a.binding_map(names, 0.001)
    assert len(doc["objects"]) == 87
    assert doc["scene_units_per_metre"] == 1000
    assert doc["objects"]["Grain 00"]["target"] == "石料_甲"
    assert doc["objects"]["Grain 48"]["kind"] == "steel"
    assert doc["objects"]["Flow 04"]["first"] == 961
    assert doc["objects"]["Surface 48x24"]["channel"] == "shape_keys"
    assert doc["source_axes"] == "zxy"


@pytest.mark.parametrize(
    "names,scale",
    [
        ({"Grain 00": "Grain 01"}, 1.0),
        ({"Grain 00": "Mill.Drive"}, 1.0),
        ({"Grain 00": "Mill.Drum"}, 1.0),
        ({"Grain 54": "extra"}, 1),
        ({}, True),
        ({}, 0.5),
    ],
)
def test_bad_binding(names, scale):
    with pytest.raises(ValueError):
        a.binding_map(names, scale)


@pytest.fixture
def maps():
    particles = [[1.0, 2.0, 3.0, 0.02]] * 54
    scatter = [[4.0, 3.0, 2.0, 0.02]] * 54
    water = [[0.0, 0.0, 1.5]] * 1152
    flow = [[0.0] * 6] * 32
    initial = [
        {
            "frame": f,
            "tick": a.moment(f)[2],
            "camera": "cam",
            "particles": particles,
            "drum": f,
        }
        for f in range(1, 1441)
    ]
    patch = [
        {
            "frame": f,
            "particles": scatter,
            "water": water if f >= 961 else [],
            "flow": flow if f >= 961 else [],
        }
        for f in range(481, 1201)
    ]
    return initial, patch


def test_only_three_shots_rebound(maps):
    original, patch = maps
    out = a.splice(original, patch)
    for f, (before, after) in enumerate(zip(original, out, strict=True), 1):
        if f < 481 or f > 1200:
            assert before is after
        else:
            assert (
                after["particles"] != before["particles"]
                and after["drum"] == before["drum"]
                and before["camera"] == after["camera"]
            )


@pytest.mark.parametrize(
    "bad",
    [
        {"camera": []},
        {"flow": []},
        {"frame": 1201},
        {"particles": [[1, 2, 3, 0.03]] * 54},
        {"water": [[1, 0, float("inf")]] * 1152},
    ],
)
def test_scope_and_radius_fences(maps, bad):
    original, patch = maps
    patch[-1].update(bad)
    with pytest.raises(ValueError):
        a.splice(original, patch)


def test_current_assembly_requires_matched_proof():
    original = simulate(Case(across=6, frames=2))
    proof = experiment(original, FRICTION, 1)
    for changed in (
        proof | {"source_digest": "bad"},
        proof | {"shells": 2},
        proof | {"signed_off": True},
    ):
        with pytest.raises(ValueError, match="Mismatched"):
            a.replay_combined(original, changed)
    corrupt = deepcopy(proof)
    corrupt["frames"][0]["solid_digest"] = "wrong"
    with pytest.raises(ValueError, match="Replayed"):
        a.replay_combined(original, corrupt)
