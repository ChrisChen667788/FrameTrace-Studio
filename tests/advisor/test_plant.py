"""Synthetic, in-memory industrial cases. No original customer identifiers."""

import json
import math
from copy import deepcopy
from pathlib import Path

import pytest

from frametrace.advisor import plant as p
from frametrace.advisor.catalog import validate_object


def sample(run):
    return deepcopy(p.ACTIONS[run.__name__]["example"])


@pytest.mark.parametrize("key", list(p.ACTIONS))
def test_plant_contract(key):
    action = p.ACTIONS[key]
    inputs = deepcopy(action["example"])
    out = action["run"](validate_object(inputs))
    assert out["ok"] and out["manufacturing_approved"] is False
    assert json.loads(json.dumps(validate_object(out), allow_nan=False)) == out
    assert inputs == action["example"]
    assert all(
        (Path(p.__file__).parents[1] / "studio_ops" / f"{op}.py").is_file()
        for op in action["upstream"]
    )
    with pytest.raises(ValueError):
        action["run"](dict(inputs, unexpected=True))
    del inputs[action["requires"][0]]
    with pytest.raises(ValueError):
        action["run"](inputs)


def test_plant_evidence():
    d = sample(p.plant_evidence)
    result = p.plant_evidence(d)
    assert result["claims"][1]["illustrative"] and result["claims"][0]["accepted"] == [
        "photo"
    ]
    d["claims"][1]["claim"] = "installed"
    assert not p.plant_evidence(d)["ok"]
    d["sources"][0]["revision"] = "old"
    assert p.plant_evidence(d)["claims"][0]["rejected"] == ["photo"]
    d["claims"][1]["refs"] = []
    with pytest.raises(ValueError):
        p.plant_evidence(d)


def test_plant_photos():
    d = sample(p.plant_photos)
    assert p.plant_photos(d)["deduplicated"] == 1
    d["photos"][0]["sha256"] = "c" * 64
    d["wanted"].append("unknown")
    r = p.plant_photos(d)
    assert not r["ok"] and r["missing"] == ["unknown"] and r["conflicts"] == ["cam_03"]
    assert "cam_03" not in r["matched"]


def test_plant_scale():
    exact = {
        "model_unit": "in",
        "baselines": [
            {"axis": k, "model": 0.7, "drawing": 17.78, "unit": "mm"} for k in "XYZ"
        ],
        "tolerance_mm": 0,
    }
    assert p.plant_scale(exact)["errors_mm"] == [0.0, 0.0, 0.0]
    d = sample(p.plant_scale)
    assert p.plant_scale(d)["scale_spread"] == 0
    d["baselines"][0]["model"] = 1.21
    r = p.plant_scale(d)
    assert not r["ok"] and r["errors_mm"][0] == pytest.approx(10)
    d["baselines"].pop(0)
    assert p.plant_scale(d)["missing"] == ["X"]
    d["model_unit"] = "unitless"
    with pytest.raises(ValueError):
        p.plant_scale(d)


def test_plant_winding():
    d = sample(p.plant_winding)
    result = p.plant_winding(d)
    assert result["reversed"] == [0] and result["conflicting_edges_before"] == 3
    assert result["algebraic_mm3"] == pytest.approx(1000 / 6)
    fixed = p.plant_winding(dict(d, triangles=result["triangles"]))
    assert (
        fixed["invariant_sha256"] == result["invariant_sha256"]
        and not fixed["reversed"]
    )
    inverted = p.plant_winding(
        dict(d, triangles=[f[::-1] for f in result["triangles"]])
    )
    assert len(inverted["reversed"]) == 4
    d["triangles"][2] = d["triangles"][0][::-1]
    with pytest.raises(ValueError, match="重面"):
        p.plant_winding(d)
    d = sample(p.plant_winding)
    d["points_mm"].append([5, 6, 7])
    d["triangles"].append([1, 3, 4])
    with pytest.raises(ValueError):
        p.plant_winding(d)


def test_plant_datum():
    d = sample(p.plant_datum)
    assert p.plant_datum(d)["offset_mm"] == [0] * 4
    d["export_mm"][1][0] *= -1
    r = p.plant_datum(d)
    assert not r["ok"] and r["mirrored"] and r["max_span_error_mm"] == 0
    d["export_mm"][3][2] = 0
    with pytest.raises(ValueError, match="退化"):
        p.plant_datum(d)


def test_plant_archive():
    d = sample(p.plant_archive)
    d["assets"][1]["links"] = ["main"]
    r = p.plant_archive(d)
    assert r["ok"] and r["weak_only"] == ["old"] and r["packed"] == [["main", "normal"]]
    d["assets"][1]["links"].append("old")
    r = p.plant_archive(d)
    assert not r["ok"] and r["missing"] == ["old"] and not r["weak_only"]


def test_plant_slurry():
    d = sample(p.plant_slurry)
    assert p.plant_slurry(d)["solid_residual_kg_s"] == 0
    d["streams"][2]["solids_pct"] = 30
    r = p.plant_slurry(d)
    assert (
        not r["ok"]
        and r["solid_residual_kg_s"] == -6
        and r["liquid_residual_kg_s"] == 6
    )
    d["streams"][0]["solids_pct"] = 101
    with pytest.raises(ValueError):
        p.plant_slurry(d)


def test_plant_circuit():
    d = sample(p.plant_circuit)
    missing = p.plant_circuit({**d, "recycle": []})
    assert not missing["ok"] and missing["missing_recycle"]
    assert p.plant_circuit(d)["valid_loops"] == [["separator", "mill"]]
    d["main"][0].reverse()
    r = p.plant_circuit(d)
    assert (
        not r["ok"] and r["wrong_direction"] and r["disconnected"] and r["broken_loops"]
    )
    with pytest.raises(ValueError):
        p.plant_circuit(dict(d, recycle=[["mill", "none"]]))


def test_plant_section():
    d = sample(p.plant_section)
    loop = p.plant_section(d)["loops"][0]
    assert loop["points_mm"][0] == loop["points_mm"][-1]
    assert loop["perimeter_mm"] == pytest.approx(12 + math.sqrt(72))
    assert all(z == 4 for _, _, z in loop["points_mm"])
    assert not p.plant_section(dict(d, offset_mm=12))["ok"]
    with pytest.raises(ValueError):
        p.plant_section(dict(d, offset_mm=0))


def test_plant_trace():
    d = sample(p.plant_trace)
    r = p.plant_trace(d)
    assert (
        r["port_frames"]["turn"] == 15
        and r["frames_xyz"][3] == [15, 3, 0, 0]
        and r["frames_xyz"][-1] == [19, 3, 4, 0]
    )
    with pytest.raises(ValueError):
        p.plant_trace(dict(d, ports=["feed", "over"]))
    d["path"][1]["p"] = [0, 0, 0]
    with pytest.raises(ValueError):
        p.plant_trace(d)


def test_plant_screen():
    boundary = {
        "aperture_mm": 0.4,
        "guard_mm": 0.1,
        "grains": [{"id": "A", "size_mm": 0.3, "mass_g": 1, "branch": "under"}],
    }
    assert p.plant_screen(boundary)["review"] == ["A"]
    d = sample(p.plant_screen)
    assert p.plant_screen(d)["mass_g"] == {"over": 5, "under": 2, "review": 0}
    d["grains"][0]["branch"] = "under"
    d["grains"][1]["size_mm"] = 8.2
    r = p.plant_screen(d)
    assert (
        not r["ok"]
        and r["mislabeled"] == [{"grain": "A", "expected": "over"}]
        and r["review"] == ["B"]
    )


def test_plant_drive():
    d = sample(p.plant_drive)
    d["links"].reverse()
    assert p.plant_drive(d)["degrees_per_frame"]["B"] == -24
    d["links"][0]["observed_rpm"] = 120
    assert p.plant_drive(d)["mismatched"] == ["B"]
    d["links"][1]["parent"] = "B"
    with pytest.raises(ValueError, match="环"):
        p.plant_drive(d)


def test_plant_disc():
    d = sample(p.plant_disc)
    assert p.plant_disc(d)["expected_cues"]["release"] == 38
    d["phases"][3]["vacuum"] = True
    d["phases"][4].update(sector="F4", start=43)
    r = p.plant_disc(d)
    assert not r["ok"] and [v["issue"] for v in r["issues"]] == [
        "state",
        "sector",
        "timing",
    ]
    d["phases"][0]["vacuum"] = 1
    with pytest.raises(ValueError):
        p.plant_disc(d)


def test_plant_belt():
    d = sample(p.plant_belt)
    assert p.plant_belt(d)["schedule"][-1]["arrival_frame"] == 148
    d["legs"][0]["dwell_s"] = 0
    assert p.plant_belt(d)["mistimed"] == ["belt2"]
    d["legs"][0]["target"] = "other"
    with pytest.raises(ValueError):
        p.plant_belt(d)


def test_plant_sampling():
    d = sample(p.plant_sampling)
    assert p.plant_sampling(d)["min_integer_fps"] == 17
    r = p.plant_sampling(dict(d, fps=16))
    assert not r["ok"] and r["ambiguous"] and r["apparent_rpm"] is None
    assert p.plant_sampling(dict(d, fps=8))["stroboscopic"]
    assert p.plant_sampling(dict(d, fps=12))["apparent_rpm"] < 0


def test_plant_clearance():
    d = sample(p.plant_clearance)
    assert p.plant_clearance(d)["min_gap_mm"] == 1
    d["keys"][1]["a"][1] = -4
    r = p.plant_clearance(d)
    assert (
        not r["ok"]
        and r["closest_frame"] == 6
        and r["min_gap_mm"] == -3
        and r["violating_segments"] == [0]
    )
    d["keys"].reverse()
    with pytest.raises(ValueError):
        p.plant_clearance(d)


def test_plant_views():
    d = sample(p.plant_views)
    assert p.plant_views(d)["comparison"][0]["phase_error_deg"] == 2
    d["cutaway"][0]["part"] = "F4"
    assert not p.plant_views(d)["ok"]
    d["cutaway"][0]["id"] = "other"
    r = p.plant_views(d)
    assert r["missing"] == ["release"] and r["extra"] == ["other"]


def test_plant_coverage():
    d = sample(p.plant_coverage)
    assert p.plant_coverage(d)["cues"][0]["visible_frames"] == 21
    d["shots"][1]["start"] = 25
    r = p.plant_coverage(d)
    assert not r["ok"] and r["cues"][0]["missing"] == [[22, 25]]
    d["shots"][1]["visible"] = []
    assert p.plant_coverage(d)["cues"][0]["missing"] == [[22, 31]]


def test_plant_reuse():
    d = sample(p.plant_reuse)
    r = p.plant_reuse(d)
    assert r["candidates"] == ["shell"] and not r["submit_allowed"]
    assert p.plant_reuse(dict(d, usage="engineering"))["route"] == "request_drawing"
    d["library"][0]["verified_sha256"] = "e" * 64
    assert p.plant_reuse(d)["route"] == "review_library"
    d["library"] = []
    assert p.plant_reuse(d)["route"] == "quote_only"
    d["orders"] = [
        {"id": "J1", "request_sha256": d["request_sha256"], "state": "unknown"}
    ]
    r = p.plant_reuse(d)
    assert (
        not r["ok"]
        and not r["submit_allowed"]
        and r["reconcile"] == ["J1"]
        and r["route"] == "reconcile_existing"
    )


def test_plant_review():
    d = sample(p.plant_review)
    r = p.plant_review(d)
    assert (
        r["features"][0]["margin_mm"] == 0.015
        and r["ready_for_review"]
        and not r["certificate_verified"]
        and r["requires_signoff"]
    )
    assert not p.plant_review(dict(d, reviewer="d1"))["ok"]
    assert not p.plant_review(dict(d, inspection_sha256="f" * 64))["ok"]
    d["readings"][0]["uncertainty_mm"] = 0.03
    r = p.plant_review(d)
    assert not r["ready_for_review"] and r["features"][0]["assessment"] == "overlap"
    d["readings"][0]["measured_mm"] = 18
    assert p.plant_review(d)["features"][0]["assessment"] == "outside"
    d["readings"][0]["id"] = "shaft"
    assert p.plant_review(d)["missing"] == ["bore"]
