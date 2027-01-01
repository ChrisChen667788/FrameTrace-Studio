"""Synthetic scale and witness tests. No measured machine values."""

import json
from math import pi, sqrt

import pytest

from frametrace.cg_field import Source, digest
from frametrace.cg_fluid import grid
from frametrace.cg_similarity import compare, scaled


@pytest.fixture()
def study():
    x, z, bed = grid()
    sim = {
        "schema": "frametrace.cg-fluid.v1",
        "calibrated": False,
        "fps": 24,
        "x": x,
        "z": z,
        "bed": bed,
        "dx": 0.125,
        "omega": 2.0,
        "strain": 0.01,
        "seed": 9,
        "drag": 2.0,
        "buoyancy": True,
        "level": -0.5,
        "fluid_hz": 480,
        "step_hz": 3840,
        "frames": [{"t": i / 24} for i in range(45)],
    }
    mill = {
        "scope": "design_only",
        "working_diameter_mm": None,
        "nominal_diameter_mm": 8000.0,
        "nominal_length_mm": 9000.0,
        "excerpts": [
            {"scope": "design_only", "source": "d", "page": i, "quote": q}
            for i, q in enumerate(("球磨机Φ8m×9m", "Φ8000mm×9000mm球磨机"), 1)
        ],
    }
    field = {
        "case": "test",
        "schema": "frametrace.cg-field.v1",
        "sources": [{"kind": "design_pdf", "sha256": "b" * 64, "id": "d"}],
        "checks": {
            "mill": {"op": "mill_spec", "result": mill},
            "rotation": {"result": {"apparent_hz": 10, "rpm": 170}},
        },
    }
    return field, sim


def test_froude_invariant_and_editorial_speed_excluded(study):
    f, s = study
    r = compare(f, s)
    assert r["simulation"]["fr"] == pytest.approx(4 / 9.81)
    d = r["design_only"]
    assert d["time_factor"] == 2
    assert d["equal_fr_rpm"] == pytest.approx(30 / pi)
    assert d["equal_fr_check"] == pytest.approx(4 / 9.81)
    assert d["fr_if_original_omega"] == pytest.approx(16 / 9.81)
    assert r["shot_intervals"][-1]["nominal_equal_fr_duration_s"] == pytest.approx(2.6)
    assert r["operating_observations"] is None
    assert r["calibrated"] is False
    assert r["simulation_updates"] == []
    f["checks"]["rotation"]["result"]["rpm"] = 3000
    assert compare(f, s) == r
    assert scaled(1, -2, 2)["equal_fr_omega_rad_s"] == pytest.approx(-sqrt(2))


@pytest.mark.parametrize(
    "change", ["radius", "diameter", "working", "page", "bed", "clock"]
)
def test_reject_mixed_scales(study, change):
    field, sim = study
    m = field["checks"]["mill"]["result"]
    if change == "radius":
        sim["radius"] = 3
    elif change == "diameter":
        m["nominal_diameter_mm"] = 42
    elif change == "working":
        m["working_diameter_mm"] = 8000
    elif change == "page":
        m["excerpts"][1]["page"] = 1
    elif change == "bed":
        sim["bed"][2] = 0
    else:
        sim["frames"] = sim["frames"][:2]
    with pytest.raises(ValueError):
        compare(field, sim)


def test_proof_needs_inside_liner_survey_and_same_drum_meter(study, tmp_path):
    def src(kind, **values):
        p = tmp_path / kind
        p.write_text(
            json.dumps(
                {
                    "observer": "operator",
                    "kind": kind,
                    "facts": {"case": "test", "unit": "A", "window": "shift", **values},
                }
            )
        )
        return Source(kind, kind, p, digest(p))

    survey = src("survey", working_diameter_mm=7200, inside_liner=True)
    meter = src("tachometer", measured_rpm=15, drum_shaft=True)
    proof = {
        "unit": "A",
        "window": "shift",
        "diameter_mm": 7200,
        "rpm": 15,
        "survey": survey,
        "meter": meter,
    }
    r = compare(*study, proof=proof)
    o = r["operating_observations"]
    assert o["measured_fr"] == pytest.approx((pi / 2) ** 2 * 3.6 / 9.81)
    assert o["scope"] == "operator_records_only" and not r["calibrated"]
    assert r["simulation_updates"] == []
    for change in (
        {"unit": "B"},
        {"window": "day"},
        {"diameter_mm": 8000},
        {"rpm": 35},
        {"meter": None},
    ):
        with pytest.raises(ValueError):
            compare(*study, proof=proof | change)
    meter.path.write_text("{}")
    with pytest.raises(ValueError):
        compare(*study, proof=proof)


def test_blank_intake_and_operator_records(study, tmp_path):
    from tools.cg_intake import evidence, prepare

    folder = tmp_path / "intake"
    prepare(folder, "test")
    with pytest.raises(FileExistsError):
        prepare(folder, "test")
    with pytest.raises(ValueError):
        evidence(folder, *study)
    for k, values in [
        ("survey", {"inside_liner": True, "working_diameter_mm": 4500}),
        ("tachometer", {"measured_rpm": 14, "drum_shaft": True}),
    ]:
        path = folder / (k + ".json")
        row = json.loads(path.read_text())
        row["observer"] = "obs1"
        row["facts"].update(values, unit="unit1", window="W1")
        path.write_text(json.dumps(row))
    out = evidence(folder, *study)
    assert (
        out["operating_observations"]["working_diameter_mm"] == 4500
        and not out["calibrated"]
    )
    row["facts"]["unit"] = "unit2"
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError):
        evidence(folder, *study)
