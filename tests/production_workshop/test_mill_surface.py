"""Conservation and control runs on generated, uncalibrated mill states."""

import json
import sys
from copy import deepcopy
from hashlib import sha256
from math import fsum, isfinite, pi

import pytest

from frametrace.mill_3d import simulate
from frametrace.mill_surface import compare_assay, main, solve


@pytest.fixture(scope="module")
def demo():
    return simulate(frames=20, cells=8, strain=0.006)


@pytest.fixture
def still(demo):
    static = deepcopy(demo)
    static["events"] = []
    static["frames"] = [deepcopy(demo["frames"][0]) for _ in range(5)]
    for i, row in enumerate(static["frames"]):
        row["t"] = i / 24
    return static


def test_volume_and_connectivity(demo):
    run = solve(demo, nx=32)
    assert run["feedback"] is run["calibrated"] is False
    stats = run["stats"]
    assert stats["initial_pieces"] == 12
    assert 12 < stats["final_pieces"] < 12 + stats["broken_bonds"]
    assert stats["broken_bonds"] == len(demo["events"])
    assert stats["peak_relative_volume_error"] < 1e-10
    assert 0 < stats["max_wave_cfl"] < 0.8
    assert 0.01 < stats["max_wet_excursion_m"] < 0.3
    expected = fsum(p["mass"] for p in demo["frames"][0]["particles"][:48])
    for i, f in enumerate(run["frames"]):
        assert f["t"] == i / 24
        assert len(f["y"]) == len(run["z"]) == 16
        assert all(len(r) == len(run["x"]) == 32 for r in f["y"])
        # Recompute from only exported heights, bed, grid spacing and displaced volume.
        liquid = (
            fsum(y - b for row in f["y"] for y, b in zip(row, run["bed"]))
            * run["dx"] ** 2
            - f["solid_displacement_m3"]
        )
        assert liquid == pytest.approx(stats["volume_m3"], abs=1e-12)
        assert all(b <= y <= 0 for row in f["y"] for b, y in zip(run["bed"], row))
        assert sorted(idx for p in f["components"] for idx in p["ids"]) == list(
            range(48)
        )
        assert fsum(p["kg"] for p in f["components"]) == pytest.approx(expected)
        for part in f["components"]:
            if len(part["ids"]) == 1:
                assert part["rg_ratio"] == pytest.approx(1.0)
            else:
                assert part["rg_ratio"] > 1
    exact = fsum(p["r"] ** 3 * 4 * pi / 3 for p in demo["frames"][-1]["particles"])
    assert run["frames"][-1]["solid_displacement_m3"] == pytest.approx(exact)


def test_lake_at_rest_and_dry_banks(still):
    result = solve(still, nx=24)
    assert result["stats"]["max_wet_excursion_m"] < 1e-12
    first, last = result["frames"][0]["y"], result["frames"][-1]["y"]
    for a, b in zip(first, last, strict=True):
        assert a == pytest.approx(b, rel=0.0, abs=1e-14)
    assert all(row[0] == result["bed"][0] for row in result["frames"][0]["y"])


@pytest.mark.parametrize("axis", [3, 5])
def test_nonzero_flow_but_frozen_charge(still, axis):
    for frame in still["frames"]:
        for q in frame["fluid"]:
            q[axis] = 0.08
    result = solve(still, nx=24)
    assert result["stats"]["max_wet_excursion_m"] > 1e-5
    y = result["frames"][-1]["y"]
    assert (y[0][12] < y[-1][12]) if axis == 5 else (y[6][2] < y[6][-3])


def test_displacement_in_stagnant_liquid(demo):
    doc = deepcopy(demo)
    for frame in doc["frames"]:
        for q in frame["fluid"]:
            q[3:6] = [0.0, 0.0, 0.0]
    result = solve(doc, nx=24)
    coupled = solve(demo, nx=24)
    assert result["frames"] != coupled["frames"]
    assert result["stats"]["max_wet_excursion_m"] > 0.01
    assert (
        result["frames"][-1]["solid_displacement_m3"]
        > result["frames"][0]["solid_displacement_m3"]
    )


@pytest.mark.parametrize(
    "kwargs",
    [{"level": 0}, {"level": float("nan")}, {"nx": 31}, {"nx": False}, {"nx": 128}],
)
def test_bounds(still, kwargs):
    with pytest.raises(ValueError):
        solve(still, **kwargs)


@pytest.mark.parametrize(
    "defect",
    [
        "clock",
        "order",
        "mass",
        "density",
        "outside",
        "origin",
        "missing",
        "dx",
        "dup",
        "lying",
        "lost",
        "regrow",
        "energy",
        "timing",
        "extra",
        "strain",
    ],
)
def test_reject_corrupt_cache(demo, defect):
    doc = deepcopy(demo)
    frame = doc["frames"][-1]
    if defect == "clock":
        frame["t"] += 0.01
    if defect == "order":
        frame["particles"][0]["id"] = 1
    if defect == "mass":
        frame["particles"][0]["mass"] *= 2
    if defect == "density":
        frame["fluid"][0][6] = float("nan")
    if defect == "outside":
        frame["particles"][0]["z"] = 0.52
    if defect == "missing":
        for row in doc["frames"]:
            row["fluid"].pop()
    if defect == "dx":
        doc["dx"] = 0.01
    if defect == "origin":
        frame["fluid"].reverse()
    if defect == "dup":
        frame["fluid"][1] = frame["fluid"][0]
    if defect == "lying":
        doc["calibrated"] = True
    if defect == "lost":
        doc["events"].pop()
    if defect == "regrow":
        frame["bonds"].append(doc["events"][0]["pair"])
    if defect == "energy":
        doc["events"][0]["released_j"] *= 2
    if defect == "timing":
        doc["events"][0]["t"] = 0
    if defect == "extra":
        doc["events"].append(doc["events"][0])
    if defect == "strain":
        doc["strain"] = 0.2
    with pytest.raises(ValueError):
        solve(doc, nx=16)


HEADER = b"t_s,cut_mm,sample_kg,passing_kg\n"


@pytest.mark.parametrize(
    "row",
    [
        b"",
        b"0,0,45,9",
        b"0,115,2,9",
        b"0,115,3,NaN",
        b"0.04,110,10,9",
        b"0,100,5,3\n0,120,5,2",
        b"0,110,5,3\n0,110,5,3",
    ],
)
def test_no_forged_assay(demo, row):
    with pytest.raises(ValueError):
        compare_assay(demo, HEADER + row)


def test_assay_reporting_keeps_uncalibrated_state(demo):
    raw = HEADER + b"0,100,5,2\n0,150,5,5\n0.75,90,5,1\n"
    result = compare_assay(demo, raw)
    assert result["verified_source"] is result["calibrated"] is False
    assert result["source_sha256"] == sha256(raw).hexdigest()
    measures = result["rows"]
    assert measures[0]["proxy_fraction"] == 0
    assert measures[1]["proxy_fraction"] == 1
    assert 0 < measures[2]["proxy_fraction"] < 1
    assert measures[0]["signed_error"] == pytest.approx(-0.4)
    assert isfinite(result["mean_abs_error"])


def test_export_once_and_digest(still, tmp_path, monkeypatch):
    src = tmp_path / "in.json"
    src.write_text(json.dumps(still))
    dest = tmp_path / "out.json"
    trial = tmp_path / "assay.csv"
    trial.write_bytes(HEADER + b"0,100,10,2")
    monkeypatch.setattr(
        sys,
        "argv",
        ["mill_surface", str(src), str(dest), "--nx", "16", "--assay", str(trial)],
    )
    main()
    result = json.loads(dest.read_text())
    assert result["source_sha256"] == sha256(src.read_bytes()).hexdigest()
    assert (
        result["assay_comparison"]["source_sha256"]
        == sha256(trial.read_bytes()).hexdigest()
    )
    with pytest.raises(SystemExit):
        main()
