"""Operation 22 regressions. No machine calibration, model calls, or renderer."""

import json
import math
from copy import deepcopy

import pytest

from frametrace.fusion import LENGTH, NAMES, angle, moment
from frametrace.industrial_review import examples, run
from tools.check_mill_drive import CENTRES, audit, review


def project():
    d = examples()[22]
    d["spatial"] = {
        "rpm_steps": [],
        "meshes": {"B": {"module_mm": 1, "backlash_mm": 0, "flank": 0}},
        "guide": {"direction": [1, 0, 0], "offset_mm": 0, "axial_mm": 0},
    }
    return d


def bevel():
    d = project()
    d["axes"]["B"] = [1, 0, 0]
    d["centres_mm"].update(A=[0, 0, 50], B=[10, 0, 0])
    d["spatial"]["guide"] = {"direction": [0, 1, 0], "offset_mm": 3, "axial_mm": 4}
    d["drive"]["links"][1]["type"] = "bevel"
    d["slider"]["limits_mm"] = [16, 33]
    return d


@pytest.mark.parametrize("rpm", [0, 600, -600, 0.125])
def test_signed_speed(rpm):
    d = project()
    d["drive"]["rpm"] = rpm
    for link, x in zip(d["drive"]["links"], [rpm, -rpm / 5], strict=True):
        link["observed_rpm"] = x
    original = deepcopy(d)
    r = run(22, d)
    assert r["ok"] and not r["manufacturing_approved"] and original == d
    assert r["closure"][0]["max_unwrapped_error_deg"] == 0
    for i, f in enumerate(r["frames"]):
        assert f["phase_deg"]["B"] == pytest.approx(-rpm * i / 25)
        assert f["rod_error_mm"] < 1e-10
    if rpm == 0:
        assert r["travel_mm"] == [33, 33]
    else:
        d["drive"]["links"][1]["observed_rpm"] = rpm / 5
        assert run(22, d)["mismatched"] == ["B"]


def test_bevel_and_offset_slider():
    d = bevel()
    r = run(22, d)
    assert r["ok"] and r["connections"]["B"]["apex_mm"] == [0, 0, 0]
    projected = math.sqrt(25**2 - 4**2)
    assert r["travel_mm"] == pytest.approx(
        [math.sqrt((projected + x) ** 2 - 9) for x in (-8, 8)]
    )
    for frame in r["frames"]:
        assert frame["slider_xyz_mm"][0] == pytest.approx(14)
        assert frame["slider_xyz_mm"][2] == pytest.approx(3)
        assert math.dist(
            frame["crank_xyz_mm"], frame["slider_xyz_mm"]
        ) == pytest.approx(25)
    d["slider"]["limits_mm"][1] = r["travel_mm"][1] - 0.001
    assert max(f["slider_mm"] for f in r["frames"]) < d["slider"]["limits_mm"][1]
    assert not run(22, d)["export_enabled"]


def test_bevel_arbitrary_orientation():
    d = bevel()

    def rotate(p):
        x, y, z = p
        h = math.sqrt(2)
        return [x / h - z / h, y, x / h + z / h]

    d["axes"] = {k: rotate(v) for k, v in d["axes"].items()}
    d["motor_axis"] = rotate(d["motor_axis"])
    d["centres_mm"] = {k: rotate(v) for k, v in d["centres_mm"].items()}
    r = run(22, d)
    assert r["ok"]
    assert r["connections"]["B"]["shaft_angle_deg"] == pytest.approx(90)
    assert max(f["rod_error_mm"] for f in r["frames"]) < 1e-10


@pytest.mark.parametrize(
    "bad",
    [
        "skew",
        "module",
        "direction",
        "misaligned",
        "zero",
        "rod",
        "pitch",
        "duplicate",
        "cycle",
        "axis",
    ],
)
def test_reject_bad_pair(bad):
    d = bevel()
    if bad == "skew":
        d["centres_mm"]["B"][1] = 1
    if bad == "module":
        d["spatial"]["meshes"]["B"]["module_mm"] = 2
    if bad == "direction":
        d["spatial"]["guide"]["direction"] = [1, 0, 0]
    if bad == "misaligned":
        d["centres_mm"]["A"][0] = 2
    if bad == "zero":
        d["axes"]["B"] = [0, 0, 0]
    if bad == "rod":
        d["spatial"]["guide"]["offset_mm"] = 17
    if bad == "pitch":
        d["spatial"]["meshes"]["B"]["backlash_mm"] = -1
    if bad == "duplicate":
        d["drive"]["links"].append(d["drive"]["links"][0])
    if bad == "cycle":
        d["drive"]["links"][0]["parent"] = "B"
    if bad == "axis":
        d["axes"]["B"] = [0, 0, 1]
    with pytest.raises(ValueError):
        run(22, d)


@pytest.mark.parametrize(
    "mode,direction,space",
    [
        ("internal", 1, 40),
        ("external", -1, 60),
        ("belt", 1, 90),
        ("crossed_belt", -1, 90),
    ],
)
def test_flip_coordinate_axis(mode, direction, space):
    d = project()
    d["axes"]["B"] = [0, 0, -1]
    d["centres_mm"]["B"][0] = space
    d["drive"]["links"][1].update(type=mode, observed_rpm=-direction * 120)
    if mode.endswith("belt"):
        d["spatial"]["meshes"] = {}
    d["closure"][0]["numerator"] = -direction
    assert run(22, d)["ok"]


def test_backlash_reversal_and_stop():
    d = project()
    d["frames"] = 8
    d["drive"]["rpm"] = 50
    d["drive"]["links"][0]["observed_rpm"] = 50
    d["drive"]["links"][1]["observed_rpm"] = -10
    d["spatial"]["rpm_steps"] = [{"frame": 2, "rpm": 0}, {"frame": 4, "rpm": -50}]
    d["spatial"]["meshes"]["B"].update(backlash_mm=math.radians(1.5) * 50, flank=-1)
    r = run(22, d)
    assert [f["phase_deg"]["B"] for f in r["frames"]] == pytest.approx(
        [0, -2, -4, -4, -4, -3.5, -1.5, 0.5]
    )
    assert any(math.isclose(t, 4.75) for t, _ in r["connections"]["B"]["knots"])
    assert r["closure"][0]["max_unwrapped_error_deg"] == pytest.approx(1.5)
    assert r["state"] == "unresolved" and not r["export_enabled"]
    d["spatial"]["meshes"]["B"]["backlash_mm"] = 0
    assert run(22, d)["ok"]


def test_hidden_turn_and_speed_reversal():
    d = project()
    d["frames"] = 3
    d["drive"]["rpm"] = 1500
    d["drive"]["links"][0]["observed_rpm"] = 1500
    d["drive"]["links"][1]["observed_rpm"] = -300
    d["closure"][0].update(numerator=1, denominator=1)
    d["spatial"]["rpm_steps"] = [{"frame": 1, "rpm": -1500}]
    r = run(22, d)
    assert r["closure"][0]["max_unwrapped_error_deg"] == 360
    assert not r["ok"] and r["frames"][2]["phase_deg"]["B"] == 0


def test_continuous_rod_residual():
    d = project()
    d["frames"] = 3
    d["drive"]["rpm"] = 1800
    d["drive"]["links"][0]["observed_rpm"] = 1800
    d["drive"]["links"][1]["observed_rpm"] = -360
    link = {
        "a": "M",
        "b": "A",
        "local_a_mm": [3, 0, 0],
        "local_b_mm": [3, 0, 0],
        "length_mm": 5,
        "tolerance_mm": 0.01,
    }
    d["spatial"]["rods"] = [link]
    r = run(22, d)
    assert r["ok"] and r["rods"][0]["upper_error_mm"] <= 0.01
    # M completes one turn every frame. Endpoint-only checks miss the mid-frame separation.
    link.update(b="B", local_b_mm=[0, 0, 0], length_mm=math.hypot(57, 5))
    r = run(22, d)
    assert r["state"] == "unresolved" and not r["export_enabled"]
    assert r["rods"][0]["reason"] == "rod_length"
    assert r["rods"][0]["frame"] % 1 == 0.5


def _matrix(part, phase):
    c, s = math.cos(phase), math.sin(phase)
    _, y, z = CENTRES[part]
    return [
        1,
        0,
        0,
        0,
        0,
        c,
        -s,
        (y - y * c + z * s) / 1000,
        0,
        s,
        c,
        (z - z * c - y * s) / 1000,
        0,
        0,
        0,
        1,
    ]


def test_mill_matrix_source(tmp_path):
    rows = []
    for i in range(1, LENGTH + 1):
        shot, _, tick = moment(i)
        rows.append(
            {
                "frame": i,
                "view": NAMES[shot],
                "tick": tick,
                "drum": _matrix("drum", angle(i)),
                "drive": _matrix("drive", -164 / 23 * angle(i)),
            }
        )
    source = tmp_path / "frames.json"
    source.write_text(json.dumps(rows))
    result = audit(source)
    assert result["ok"] and len(result["shots"]) == 6
    rows[488]["drive"] = _matrix("drive", 164 / 23 * angle(489))
    assert review(rows)["failures"][0]["frame"] == 489
    rows[1]["drive"][7] += 0.001
    assert review(rows)["failures"][0]["pivot_mm"] == pytest.approx(1)
    rows[0]["drum"][0] = 1.02
    with pytest.raises(ValueError):
        review(rows)


def test_advisor_stop_and_direction_at_wide_tolerance():
    from frametrace.advisor.plant import plant_drive

    drive = project()["drive"]
    drive["rpm"] = 0
    for row in drive["links"]:
        row["observed_rpm"] = 0
    assert plant_drive(drive)["rpm"] == {"A": 0, "B": 0, "M": 0}
    drive["rpm"] = 0.01
    drive["links"][0]["observed_rpm"] = 0.01
    drive["links"][1]["observed_rpm"] = 0.002
    assert plant_drive(drive)["mismatched"] == ["B"]


def test_acceleration_out_of_range():
    d = project()
    d["drive"]["rpm"] = 0
    d["drive"]["links"][1].update(driving=100, driven=20)
    d["spatial"]["rpm_steps"] = [{"frame": 2, "rpm": 999999}]
    with pytest.raises(ValueError, match="转速"):
        run(22, d)


def test_spatial_review_entry():
    from frametrace.review_lab import group, parse

    d = bevel()
    data, _ = parse(json.dumps(d).encode())
    assert group(22).run(22, data) == run(22, d)
