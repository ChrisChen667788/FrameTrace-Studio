"""Analytic and geometric controls for the dedicated translational sweep."""

import json
from fractions import Fraction

import pytest

from frametrace.industrial_review.convex_sweep import sweep
from tools.convex_sweep import run


def cube():
    return {
        "points_mm": [
            [0, 0, 0],
            [1, 0, 0],
            [1, 1, 0],
            [0, 1, 0],
            [0, 0, 1],
            [1, 0, 1],
            [1, 1, 1],
            [0, 1, 1],
        ],
        "triangles": [
            [0, 1, 2],
            [0, 2, 3],
            [4, 5, 6],
            [4, 6, 7],
            [0, 1, 5],
            [0, 5, 4],
            [1, 2, 6],
            [1, 6, 5],
            [2, 3, 7],
            [2, 7, 6],
            [3, 0, 4],
            [3, 4, 7],
        ],
    }


def example(offset=0):
    def key(t, x):
        return {
            "frame": t,
            "poses": {
                "A": {"translation_mm": [x, offset, 0], "angle_deg": 0},
                "B": {"translation_mm": [0, 0, 0], "angle_deg": 0},
            },
        }

    return {
        "bodies": [{"id": key, "mesh": cube()} for key in ("A", "B")],
        "keys": [key(0, -3), key(100, 3)],
        "clearance_mm": 0,
        "uncertainty_mm": 0,
        "budget": 500,
    }


def test_middle_only_collision_has_exact_time():
    d = example()
    report = sweep(d)
    assert (
        report["state"] == "blocked"
        and not report["ok"]
        and not report["manufacturing_approved"]
    )
    assert report["segments"][0]["state"] == "penetration"
    assert report["segments"][0]["exact_frames"] == ["100/3", "200/3"]
    assert report["segments"][0]["support_vertices"] == {
        "A": [1, 2, 5, 6],
        "B": [0, 3, 4, 7],
    }
    d["bodies"].reverse()
    assert sweep(d)["segments"] == report["segments"]
    for row in d["keys"]:
        row["poses"]["A"]["translation_mm"][2] = row["frame"] * 1000
        row["poses"]["B"]["translation_mm"][2] = row["frame"] * 1000
    assert sweep(d)["segments"] == report["segments"]


def test_boundaries_contact_clearance_and_tiny_gap():
    tangent = sweep(example(1))
    assert tangent["segments"][0]["state"] == "touch"
    d = example(1.00000001)
    assert sweep(d)["ok"]
    d["uncertainty_mm"] = 0.01
    assert sweep(d)["segments"][0]["reason"] == "clearance_or_uncertainty"
    clear = example(2)
    assert sweep(clear | {"clearance_mm": 0.9})["ok"]
    assert sweep(clear | {"clearance_mm": 1.0})["state"] == "unresolved"


def test_single_instant_touch():
    d = example()
    d["keys"][0]["poses"]["A"]["translation_mm"] = [-2, 0, 0]
    d["keys"][1]["poses"]["A"]["translation_mm"] = [0, 2, 0]
    result = sweep(d)["segments"][0]
    assert result["state"] == "touch" and result["exact_frames"] == ["50", "50"]


def test_very_short_high_speed_contact():
    d = example()
    for k, x in zip(d["keys"], [-1000000, 999999], strict=True):
        k["poses"]["A"]["translation_mm"][0] = x
    first, last = map(Fraction, sweep(d)["segments"][0]["exact_frames"])
    assert last - first == Fraction(200, 1999999)


def test_edge_axis_needed_for_skew_tetrahedra():
    d = example()
    points = [
        [[0, 0, 0], [4, 0, 0], [0, 4, 0], [0, 0, 4]],
        [[0, 0, 0], [3, 1, 2], [-2, 1, 3], [1, -3, 0]],
    ]
    for part, p in zip(d["bodies"], points, strict=True):
        part["mesh"] = {
            "points_mm": p,
            "triangles": [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]],
        }
    for k in d["keys"]:
        k["poses"]["A"]["translation_mm"] = [-4, -3, 2]
    # Every face-normal projection overlaps. Projecting on the edge-cross-edge
    # axis (3,3,-1) gives max A = -11 and min B = -6, a strict gap.
    assert sweep(d)["segments"][0]["state"] == "separated"


def test_rotation_or_budget_has_no_false_approval():
    d = example()
    d["keys"][0]["poses"]["B"]["angle_deg"] = 90
    assert sweep(d)["segments"][0]["reason"] == "rotation"
    d = example()
    d["budget"] = 1
    assert sweep(d)["segments"][0]["reason"] == "axis_budget"
    d["keys"].reverse()
    with pytest.raises(ValueError, match="递增"):
        sweep(d)


def test_nonconvex_and_open_solids_cannot_be_filled():
    d = example()
    d["bodies"][0]["mesh"]["points_mm"][6] = [0.3, 0.3, 0.3]
    assert sweep(d)["segments"][0]["reason"] == "nonconvex"
    d["bodies"][0]["mesh"]["triangles"].pop()
    assert sweep(d)["segments"][0]["reason"] == "invalid_shell"


def test_report_and_no_overwrite(tmp_path):
    source = tmp_path / "source.json"
    source.write_text(json.dumps(example()))
    dest = tmp_path / "report.json"
    result = run(source, dest)
    assert json.loads(dest.read_text()) == result
    assert not result["signed_off"] and result["hit_count"] == 1
    with pytest.raises(FileExistsError):
        run(source, dest)


def simplex_case(y, z):
    d = example()
    for b in d["bodies"]:
        b["mesh"] = {
            "points_mm": [[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]],
            "triangles": [[0, 1, 2], [0, 3, 1], [0, 2, 3], [1, 3, 2]],
        }
    for k, t in zip(d["keys"], [0, 4], strict=True):
        k["frame"] = t
        k["poses"]["A"]["translation_mm"] = [t - 2, y / 4, z / 4]
    return d


def simplex_expected(y, z):
    # Unit simplex overlap requires both sums of positive/negative shifts <= 1.
    # Solve those two inequalities for x directly, without using mesh geometry.
    pos = max(y, 0) + max(z, 0)
    neg = max(-y, 0) + max(-z, 0)
    if max(pos, neg) > 4:
        return "separated", None
    kind = "touch" if max(pos, neg) == 4 else "penetration"
    return kind, [str(1 + Fraction(neg, 4)), str(3 - Fraction(pos, 4))]


def test_unit_simplex_analytic_family():
    for y in range(-6, 7):
        for z in range(-6, 7):
            row = sweep(simplex_case(y, z))["segments"][0]
            assert (row["state"], row.get("exact_frames")) == simplex_expected(y, z)


def test_budget_across_key_intervals():
    d = example()
    d["keys"].append({"frame": 120, "poses": d["keys"][1]["poses"]})
    d["budget"] = sweep(d)["axes"]
    result = sweep(d)
    assert result["hit_count"] == 1 and result["unresolved"] == [[100, 120]]
    assert result["used"] == d["budget"] and not result["ok"]
