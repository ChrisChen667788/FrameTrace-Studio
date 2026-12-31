"""Behavioural checks; these never grant production acceptance."""

import json
import math
from copy import deepcopy
from itertools import pairwise
from xml.etree import ElementTree

import pytest

from frametrace.industrial_review import examples, run


def _restore(n, change):
    original = examples()[n]
    before = run(n, original)
    edited = deepcopy(original)
    change(edited)
    try:
        changed = run(n, edited)
    except ValueError:
        pass
    else:
        assert not changed["ok"]
        assert before["source_sha256"] != changed["source_sha256"]
    assert original == examples()[n]
    assert run(n, original) == before


def test_19_increment():
    # Independent circular annulus mesh (no OCCT tessellator) with opposite
    # winding at its bore. Compare the exact circle and polygon perimeters.
    def annulus(n):
        vertices = [
            [r * math.cos(math.tau * i / n), r * math.sin(math.tau * i / n), z]
            for z in (0, 10)
            for r in (25, 8)
            for i in range(n)
        ]
        faces = []
        for i in range(n):
            j = (i + 1) % n
            for a, b in ((0, 2 * n), (2 * n, 3 * n), (3 * n, n), (n, 0)):
                faces.extend([[a + i, a + j, b + j], [b + j, b + i, a + i]])
        return {"points_mm": vertices, "triangles": faces}

    d = examples()[19]
    d["holes"].pop()
    d["teaching_mesh"] = annulus(64)
    for z in (1.5, 5, 8):
        r = run(19, dict(d, z_mm=z))
        assert r["ok"] and not r["missing"] and r["mesh_source"] == "provided"
        assert [q["kind"] for q in r["cad_rings"]] == ["cut", "hole"]
        for loop in r["mesh_loops"]:
            ref = r["cad_rings"][loop["cad_index"]]
            radius = ref["radius_mm"]
            assert loop["points_mm"][0] == loop["points_mm"][-1]
            assert ref["perimeter_mm"] == pytest.approx(math.tau * radius)
            assert loop["perimeter_mm"] == pytest.approx(
                128 * radius * math.sin(math.pi / 64)
            )
            assert loop["radial_bound_mm"] == pytest.approx(
                radius * (1 - math.cos(math.pi / 64))
            )
        assert ElementTree.fromstring(r["svg"]).tag.endswith("svg")
    d["holes"].append({"x": 16, "y": 0, "radius_mm": 3})
    assert run(19, d)["missing"] == [2]


def test_19_negative():
    d = examples()[19]
    for z in (0, 10, -12):
        with pytest.raises(ValueError):
            run(19, dict(d, z_mm=z))
    assert run(19, dict(d, tolerance_mm=0.0001))["state"] == "blocked"
    d["holes"][1]["x"] = 21.75
    assert run(19, d)["state"] == "unresolved"
    d["holes"][1]["x"] = 22
    with pytest.raises(ValueError):
        run(19, d)


def test_19_rollback():
    _restore(19, lambda d: d.update(z_mm=-1))


def test_20_increment():
    r = run(20, examples()[20])
    assert [e["arrival"] for e in r["events"]] == [0, 24, 56, 80]
    assert [e["leave"] for e in r["events"]] == [0, 32, 56, 80]
    assert all(q["local_mm"] == [30, 0, 0] for q in r["frames"][24:33])
    for q in r["frames"]:
        t = q["frame"] / 80
        a = math.pi * t / 2
        x, y, z = q["local_mm"]
        assert q["world_mm"] == pytest.approx(
            [
                x * math.cos(a) - y * math.sin(a),
                y * math.cos(a) + x * math.sin(a),
                z + 20 * t,
            ]
        )
        assert math.dist(q["camera_mm"], q["world_mm"]) == pytest.approx(120)
    assert r["plate_locked"] and not r["replace_subject"]


def test_20_negative():
    d = examples()[20]
    t = d["trace"]
    for patch in ({"ports": ["feed", "over"]}, {"first": 81}, {"last": 9}):
        with pytest.raises(ValueError):
            run(20, dict(d, trace=dict(t, **patch)))
    t["path"][1]["p"] = [0, 0, 0]
    with pytest.raises(ValueError):
        run(20, d)


def test_20_rollback():
    _restore(20, lambda d: d.update(pause_frames={"missing": 1}))


def test_21_increment():
    d = examples()[21]
    for orientation in ["landscape", "portrait"]:
        r = run(21, dict(d, orientation=orientation, colour=False))
        a, b = r["markers"]
        assert r["audit"]["mass_g"] == {"over": 5, "under": 2, "review": 0}
        assert a["radius_px"] > b["radius_px"] and a["shape"] != b["shape"]
        for row, axis in ((a, 0), (b, 1)):
            assert len(row["xy_px"]) == 20
            assert all(
                p[axis] < q[axis] and p[1 - axis] == q[1 - axis]
                for p, q in pairwise(row["xy_px"])
            )
        assert "#ffffff" in r["svg"]
        ElementTree.fromstring(r["svg"])


def test_21_negative():
    d = examples()[21]
    d["screen"]["grains"][0]["branch"] = "under"
    assert run(21, d)["audit"]["mislabeled"] == [{"grain": "A", "expected": "over"}]
    d["screen"]["grains"][0].update(size_mm=8.2, branch="review")
    r = run(21, d)
    assert r["state"] == "unresolved"
    m = next(q for q in r["markers"] if q["grain"] == "A")
    assert m["shape"] == "diamond" and all(p == m["xy_px"][0] for p in m["xy_px"])
    d["screen"]["grains"][1]["id"] = "<script>"
    with pytest.raises(ValueError):
        run(21, d)


def test_21_rollback():
    _restore(21, lambda d: d["screen"]["grains"][1].update(size_mm=8))


def test_22_increment():
    d = examples()[22]
    for mode, sign in [("external", -1), ("internal", 1), ("belt", 1)]:
        d["drive"]["links"][1].update(type=mode, observed_rpm=sign * 120)
        d["closure"][0]["numerator"] = sign
        r = run(22, d)
        assert r["ok"] and r["export_enabled"] and r["travel_mm"] == [17, 33]
        for i, f in enumerate(r["frames"]):
            angle = sign * i * 24
            assert f["phase_deg"] == {"M": i * 120, "A": i * 120, "B": angle}
            assert f["rod_error_mm"] < 1e-9
            assert f["slider_mm"] == pytest.approx(
                8 * math.cos(math.radians(angle))
                + math.sqrt(625 - 64 * math.sin(math.radians(angle)) ** 2)
            )


def test_22_negative():
    d = examples()[22]
    d["closure"][0]["phase_deg"] = 0.11
    assert run(22, d)["state"] == "unresolved" and not run(22, d)["export_enabled"]
    d["closure"] = []
    d["drive"]["links"][1]["observed_rpm"] = 120
    assert run(22, d)["mismatched"] == ["B"]
    d["centres_mm"]["A"] = [1, 0, 0]
    with pytest.raises(ValueError):
        run(22, d)
    d = examples()[22]
    d["slider"]["limits_mm"] = [17.001, 33]
    r = run(22, d)
    # Full travel fails even though each sampled position appears safe.
    assert not r["ok"] and min(f["slider_mm"] for f in r["frames"]) > 17.001
    for name in ("B", "missing"):
        d["drive"]["links"][0]["parent"] = name
        with pytest.raises(ValueError):
            run(22, d)


def test_22_rollback():
    _restore(22, lambda d: d["axes"].update(B=[0, 1, 0]))


def test_23_increment():
    d = examples()[23]
    d["subtitles"]["scrape"] += 1
    r = run(23, d)
    assert r["ok"] and r["observed_match"] == 58 and r["occluded"] == [15, 16]
    for q in r["frames"]:
        assert q["part"] == "F3" and q["fixed_blade_deg"] == 135 and q["camera"] == "C1"
        assert q["angle_deg"] == pytest.approx(90 + 45 * min(q["frame"] / 24, 1))
        assert (q["arrow_xy"] is None) == (q["frame"] in r["occluded"])


def test_23_negative():
    d = examples()[23]
    d["observations"][5]["sector"] = "F4"
    d["subtitles"]["scrape"] += 3
    d["fixed_blade_deg"] = 0
    r = run(23, d)
    assert {"identity", "subtitle", "blade_misaligned"} == {
        q["kind"] for q in r["issues"]
    }
    d["disc"]["phases"][3]["vacuum"] = True
    d["disc"]["phases"][1]["start"] += 1
    assert {q["frame"] for q in run(23, d)["issues"]} == {25, 38}


def test_23_rollback():
    _restore(23, lambda d: d["observations"].pop())


def test_24_increment():
    d = examples()[24]
    r = run(24, d)
    assert r["ok"] and r["last_frame"] == 154
    a, b = r["segments"]
    assert a["release_frame"] == 82 and b["start_frame"] == 82
    assert a["knots"][1]["v_m_s"] == pytest.approx(math.sqrt(4.2))
    d["legs"][0]["dwell_s"] += 2
    q = run(24, d)
    assert q["affected"] == ["B2"] and not q["blocked"]
    assert q["proposed_cues"] == [
        {"id": "B2", "camera_frame": 202, "audio_sample": b["audio_sample"] + 96000}
    ]
    assert a["camera_frame"] == q["segments"][0]["camera_frame"]


def test_24_negative():
    d = examples()[24]
    d["legs"][0]["path_m"][-1][0] = 6
    with pytest.raises(ValueError):
        run(24, d)
    d["legs"][1]["path_m"][0][0] = 6
    r = run(24, d)
    assert r["blocked"] == ["B1"] and not r["proposed_cues"]
    with pytest.raises(ValueError):
        run(24, dict(d, destination="reject"))


def test_24_rollback():
    _restore(24, lambda d: d["legs"][0].update(transition_s=0))


def test_25_increment():
    d = examples()[25]
    r = run(25, dict(d, rpm=150))
    assert [q["alias"] for q in r["rates"]] == ["reverse", "critical", "none"]
    assert r["acceptable_fps"] == [60] and r["state"] == "unresolved"
    assert r["full_frame_min_fps"] == 31
    for q in r["rates"]:
        assert len(q["samples"]) == q["fps"] + 1
        assert q["samples"][-1]["physical_deg"] == 900


def test_25_negative():
    d = examples()[25]
    assert run(25, dict(d, rpm=-240))["rates"][0]["alias"] == "still"
    q = run(25, dict(d, shutter_deg=360))["rates"][0]
    assert not q["acceptable"] and q["recommended_shutter_max_deg"] == 288
    with pytest.raises(ValueError):
        run(25, dict(d, stride=True))


def test_25_rollback():
    _restore(25, lambda d: d.update(stride=2))


def test_26_increment():
    d = examples()[26]
    r = run(26, d)
    assert r["state"] == "blocked" and r["enclosing_spheres"]["closest_frame"] == 10
    a, b = r["first_violation_bracket"]
    assert a <= 8 <= b and b - a < 0.001
    for k in d["keys"]:
        k["poses"]["A"]["centre_mm"][0] = 6
    clear = run(26, d)
    assert clear["ok"] and not clear["enclosing_spheres"]["ok"]
    assert min(q[2] for q in clear["separated_intervals"]) > 0
    # Pure rotation with end poses clear and a collision in the middle.
    d["bodies"][1]["half_length_mm"] = 0
    for k, theta in zip(d["keys"], (-90, 90)):
        k["poses"]["A"].update(centre_mm=[-3, 0, 0], angle_deg=theta)
    assert run(26, d)["state"] == "blocked"


def test_26_negative():
    d = examples()[26]
    r = run(26, dict(d, budget=1))
    assert r["exhausted"] and r["unresolved"] and r["state"] == "unresolved"
    with pytest.raises(ValueError):
        run(26, dict(d, keys=d["keys"][::-1]))
    for k in d["keys"]:
        k["poses"]["A"]["centre_mm"] = [0, 0, 2]
    assert run(26, d)["state"] == "unresolved"


def test_26_rollback():
    d = examples()[26]
    for k in d["keys"]:
        k["poses"]["A"]["centre_mm"][0] = 6
    original = run(26, d)
    assert original["ok"] and run(26, dict(d, budget=1))["state"] == "unresolved"
    assert original == run(26, d)


@pytest.mark.parametrize("n", range(19, 27))
def test_operation_contract(n):
    d = json.loads(json.dumps(examples()[n]))
    snapshot = deepcopy(d)
    r = run(n, d)
    assert d == snapshot and r["operation"] == n
    assert not r["independent_acceptance"] and not r["manufacturing_approved"]
    json.dumps(r, allow_nan=False)
    with pytest.raises(ValueError):
        run(n, dict(d, extra=float("nan")))
    with pytest.raises(ValueError):
        run(n, {})
