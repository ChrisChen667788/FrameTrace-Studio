"""OCCT fixtures with closed-form checks, invalid controls and separate-process replay."""

import json
import math
import subprocess
import sys

import pytest
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeSphere
from pytest import approx

from frametrace import cg_precision_stage as g
from frametrace import cg_precision_stage_io as io
from frametrace import cg_precision_stage_motion as m
from frametrace.cad_kernel import _cyl, write_step
from frametrace.cg_assembly_next import Scene, pose
from frametrace.fusion import sha
from tools import cg_precision_stage as cli


def box(x=2, y=2, z=2):
    return BRepPrimAPI_MakeBox(x, y, z).Shape()


def ball(r):
    return BRepPrimAPI_MakeSphere(r).Shape()


@pytest.fixture(scope="module")
def ring():
    return g.op(g.BRepAlgoAPI_Cut, _cyl(0, 0, 0, 10, 4), _cyl(0, 0, -1, 6, 6))


@pytest.fixture(scope="module")
def panel(tmp_path_factory):
    p = tmp_path_factory.mktemp("occt") / "panel.step"
    write_step(
        {"kind": "plate", "thickness": 4, "hole_diameter": 2},
        (30, 20, 5, [(10, 0), (-10, 0)]),
        p,
    )
    return p


def job(panel):
    return {
        "scene": {
            "assembly": "fixture",
            "revision": "R1",
            "parts": [
                {
                    "id": "plate",
                    "drawing": "drawing",
                    "revision": "R2",
                    "material": "steel",
                    "unit": "cm",
                    "size": [3, 2, 0.4],
                    "mass_kg": 0.02,
                }
            ],
            "nodes": [
                {
                    "id": "root",
                    "parent": None,
                    "part": None,
                    "local": pose([0, 0, 3], [0, 0, 90]),
                },
                {"id": "one", "parent": "root", "part": "plate", "local": pose()},
                {
                    "id": "two",
                    "parent": "root",
                    "part": "plate",
                    "local": pose([0, 0, 7]),
                },
            ],
        },
        "files": {"plate": {"file": panel.name, "sha256": sha(panel)}},
        "tolerance_mm": 0.001,
        "minimum_mm": 0.1,
        "seats": [],
        "moves": {"two": {"offset": [0, 0, -4]}},
        "routes": {"two": [{"delta": [0, 0, -8]}]},
    }


def test_v1001_provenance(panel):
    s, h = g.read_step(panel, sha(panel))
    assert h == sha(panel) and g.volume(s) > 0
    with pytest.raises(ValueError):
        g.read_step(panel, "0" * 64)


def test_v1002_topology(ring):
    face = next(g.entities(ring, g.TopAbs_FACE))
    for bad in (face, ring.Reversed()):
        with pytest.raises(ValueError):
            g.valid(bad)


def test_v1003_dimensions(ring):
    result = g.describe(ring)
    assert result["size_mm"] == approx([20, 20, 4])
    assert result["volume_mm3"] == approx(256 * math.pi)
    assert result["area_mm2"] == approx((128 + 2 * 16 * 4) * math.pi)


def test_v1004_inertia(ring):
    r = g.balance(ring, 7800)
    assert r["kg"] == approx(256 * math.pi * 7.8e-6)
    assert r["inertia_kg_mm2"][2][2] == approx(r["kg"] * 68)
    assert r["center_mm"] == approx((0, 0, 2))


def test_v1005_void(ring):
    assert [g.classify(ring, (x, 0, 2)) for x in (1, 6, 8, 12)] == [
        "outside",
        "boundary",
        "inside",
        "outside",
    ]


def test_v1006_ray(ring):
    spans = g.ray(ring, (-11, 0, 2), (11, 0, 2))
    assert (
        len(spans) == 2 and spans[0] == approx([1, 5]) and spans[1] == approx([17, 21])
    )
    with pytest.raises(ValueError):
        g.ray(ring, (6, 0, 1), (6, 0, 3))


def test_v1007_blind(ring):
    blind = g.op(g.BRepAlgoAPI_Cut, _cyl(0, 0, 0, 10, 5), _cyl(0, 0, 2, 6, 6))
    assert g.bores(ring)[0]["through"] and not g.bores(blind)[0]["open_axis"]


def test_v1008_circle(panel):
    s, _ = g.read_step(panel)
    holes = [h for h in g.bores(s) if h["radius"] < 2]
    p = g.bolt_pattern(holes)
    assert p["pcd_mm"] == approx(20) and p["pitch_deg"] == approx([180, 180])


def test_v1009_ligaments(panel):
    holes = g.bores(g.read_step(panel)[0])
    assert [p["wall_mm"] for p in g.ligaments(holes)] == approx([4, 4, 18])


def test_v1010_wall_map():
    body = g.op(g.BRepAlgoAPI_Cut, box(12, 10, 5), _cyl(5, 5, 1, 1, 6))
    assert [p["state"] for p in g.stock_map(body, [1, 5, 14], [5], 2)] == [
        "ok",
        "thin",
        "void",
    ]


def test_v1011_oblique(ring):
    r = g.section_report(g.section(ring, (0, 0, 2), (0.1, 0, 1)))
    assert r["area_mm2"] == approx(64 * math.pi * math.sqrt(1.01))
    with pytest.raises(ValueError):
        g.section(ring, (0, 0, 30))


def test_v1012_sections(ring):
    axial = g.section_report(g.section(ring, (0, 0, 2)))
    radial = g.section_report(g.section(ring, (0, 0, 2), (1, 0, 0)))
    assert axial["holes"] == 1 and axial["perimeter_mm"] == approx(32 * math.pi)
    assert (
        radial["islands"] == 2
        and radial["holes"] == 0
        and radial["area_mm2"] == approx(32)
    )


def test_v1013_bending(ring):
    annulus = g.section(ring, (0, 0, 1))
    assert g.bending(annulus, (0, 1, 0)) == approx(math.pi * (10**4 - 6**4) / 4)
    with pytest.raises(ValueError):
        g.bending(annulus, (1, 1, 1))
    cut = g.section(box(4, 2, 3), (0, 0, 1))
    assert g.bending(cut, (1, 0, 0)) == approx(4 * 2**3 / 12)
    assert g.bending(cut, (0, 1, 0)) == approx(2 * 4**3 / 12)


def test_v1014_curves(ring):
    cut = g.section(ring, (0, 0, 1))
    curves = g.profiles(cut, 12)
    assert len(curves) == 2 and all(
        len(c) == 13 and math.dist(c[0], c[-1]) < 1e-7 for c in curves
    )
    assert sorted(math.hypot(*c[5][:2]) for c in curves) == approx([6, 10])


def test_v1015_stack(ring):
    assert g.slice_stack(ring, [0.5, 2, 3.5])["trapezoidal_mm3"] == approx(
        3 * 64 * math.pi
    )
    with pytest.raises(ValueError):
        g.slice_stack(ring, [0.1, 3, 2])


def test_v1016_rigid(ring):
    turned = g.pose(ring, (3, 0, 0), (1, 0, 0), 90, pivot=(0, 0, 1))
    assert g.props(turned).CentreOfMass().Coord() == approx((3, -1, 1))
    assert g.volume(turned) == approx(g.volume(ring))


def test_v1017_witness(ring):
    d = g.distance(ring, _cyl(1, 0, 0, 3, 4))
    assert d["gap_mm"] == approx(2) and math.dist(d["left"], d["right"]) == approx(2)
    assert d["right"][0] == approx(4)


def test_v1018_defect(ring):
    r = g.defect(ring, (7, 0, 2))
    assert (
        r["face"] == g.bores(ring)[0]["face"]
        and r["projection"] == approx([6, 0, 2])
        and r["signed_mm"] == approx(-1)
    )
    assert g.defect(ring, (2, 0, 2))["signed_mm"] == approx(4)


def test_v1019_stock(ring):
    diff = g.compare(_cyl(0, 0, 0, 10, 4), ring)
    assert (
        not diff["added"]
        and diff["removed"][0]["center"] == approx([0, 0, 2])
        and diff["delta_mm3"] == approx(-144 * math.pi)
    )


def test_v1020_regions(ring):
    bar = g.pose(box(24, 1, 1), (-12, -0.5, 1))
    r = g.joint(bar, ring)
    assert len(r["regions"]) == 2 and r["state"] == "overlap"
    assert 8 < r["overlap_mm3"] < 8.1


def test_v1021_contained():
    r = g.joint(ball(5), ball(1))
    assert r["state"] == "contained" and r["overlap_mm3"] == approx(4 * math.pi / 3)


def test_v1022_seat():
    a = box()
    b = g.pose(a, (2, 1, 0))
    assert g.seat_area(a, b) == approx(2)
    assert g.seat_area(a, g.pose(a, (2, 2, 0))) == approx(0)


def test_v1023_union():
    joined = g.union(box(), g.pose(box(), (1, 0, 0)))
    assert joined == approx({"volume_mm3": 12, "area_mm2": 32, "bodies": 1})


def test_v1024_gauge(ring):
    h = g.bores(ring)[0]
    assert g.joint(ring, m.gauge(h, 5))["gap_mm"] == approx(1)
    assert g.joint(ring, m.gauge(h, 7))["overlap_mm3"] == approx(52 * math.pi)


def test_v1025_limits():
    assert m.tolerance([10, 10.1], [9.8, 9.9])["fit"] == "clearance"
    assert m.tolerance([10, 10.1], [9.8, 9.9], 0.04, 0.02)["fit"] == "review"
    assert m.tolerance([10, 10.1], [10.2, 10.4])["fit"] == "interference"


def test_v1026_thermal():
    hot = m.thermal(99.99, 12, 100)
    assert m.tolerance([100, 100], [hot, hot])["fit"] == "interference" and hot > 100


def test_v1027_skew(ring):
    h = g.bores(ring)[0]
    assert m.tilt(h, 5, (0, 0), (0.3, 0, 1))["state"] == "clash"
    assert m.tilt(h, 5, (0, 0), (0.23, 0, 1))["state"] == "uncertain"


def test_v1028_engagement(ring):
    h = g.bores(ring)[0]
    assert m.engagement(h, -1, 1) == {
        "engaged_mm": 1,
        "fraction": 0.25,
        "above_mm": 0,
        "below_mm": 1,
    }
    assert m.engagement(h, 5, 7)["fraction"] == 0


def test_v1029_register(panel):
    holes = g.bores(g.read_step(panel)[0])
    r = m.register(
        holes,
        [(10, 0, 2), (-10, 0, 1.8), (0, 0, 10), (0, 0, 11), (9, 2, 2)],
        0.01,
        0.05,
    )
    assert [a["state"] for a in r["observations"]] == [
        "ok",
        "diameter",
        "ambiguous",
        "ambiguous",
        "missing",
    ]
    assert len(r["unassigned_faces"]) == 1


def test_v1030_tunnel():
    obstacle = box(0.05, 2, 2)
    moving = g.pose(box(), (-12, 0, 0))
    assert g.joint(obstacle, g.pose(moving, (30, 0, 0)))["state"] == "clear"
    r = m.stroke(obstacle, moving, (30, 0, 0), 3)
    assert r["state"] == "limit" and r["time_s"] == approx(1)


def test_v1031_turn():
    a = _cyl(0, 5, 0, 0.5, 1)
    b = _cyl(5, 0, 0, 0.5, 1)
    r = m.stroke(a, b, g.ZERO, angle=180)
    assert r["state"] == "limit" and r["time_s"] == approx(
        0.5 - 2 * math.asin(0.1) / math.pi
    )
    assert m.stroke(a, b, g.ZERO, angle=180, budget=2)["state"] == "unresolved"


def test_v1032_closing():
    r = m.closing(box(), g.pose(box(), (12, 0, 0)), (8, 0, 0), (-12, 0, 0), 4)
    assert (
        r["time_s"] == approx(2)
        and r["left"][0] == approx(6)
        and r["right"][0] == approx(6)
    )


def test_v1033_brake():
    r = m.stroke(g.pose(box(), (12, 0, 0)), box(), (10, 0, 0), 2, keepout=2)
    assert r["time_s"] == approx(1.6)
    assert m.stopping(r, 5, 5, 0.2) == approx({"runout_mm": 3.5, "latest_cue_s": 0.9})


def test_v1034_path():
    r = m.path(
        g.pose(box(), (5, 5, 0)),
        box(),
        [{"delta": (5, 0, 0), "duration": 3}, {"delta": (0, 10, 0), "duration": 5}],
    )
    assert r["segment"] == 1 and r["elapsed_s"] == approx(4.5)


def test_v1035_obstacles():
    scene = {"a": box(), "b": g.pose(box(), (9, 0, 0)), "c": g.pose(box(), (4, 0, 0))}
    r = m.route(scene, "a", [{"delta": (14, 0, 0)}])
    assert [x["obstacle"] for x in r["stops"]] == ["c", "b"]


def test_v1036_egress(ring):
    pin = m.gauge(g.bores(ring)[0], 5)
    r = m.egress(
        {"a": ring, "b": pin}, "b", [(1, 0, 0), (0, 0, 7), (0, 0, 3), (0, 0, -6)]
    )
    assert [k["mm"] for k in r] == [6, 7]


def test_v1037_pruning():
    scene = {
        "a": ball(1),
        "b": g.pose(ball(1), (2.1, 2.1, 0)),
        "c": g.pose(ball(1), (-2.11, 0, 0)),
    }
    assert list(m.candidates(scene, 0.12)) == [("a", "c")]


def test_v1038_permissions():
    edge = m.audit({"a": box(), "b": g.pose(box(), (2, 2, 0))}, seats=[["a", "b"]])
    assert (
        edge["missing_seats"] == [("a", "b")]
        and edge["issues"][0]["contact_area_mm2"] == 0
    )
    a = box()
    b = g.pose(a, (2, 0, 0))
    c = g.pose(a, (3, 0, 0))
    r = m.audit({"a": a, "b": b, "c": c}, seats=[["a", "b"], ["b", "c"]])
    assert (
        len(r["issues"]) == 1
        and r["issues"][0]["state"] == "overlap"
        and r["missing_seats"] == [("b", "c")]
    )


def test_v1039_clusters():
    r = m.audit(
        {k: g.pose(box(), (x, 0, 0)) for k, x in zip("abcde", (0, 1, 2, 10, 11))}
    )
    assert r["groups"] == [["a", "b", "c"], ["d", "e"]]


def test_v1040_budget():
    r = m.audit({"a": ball(1), "b": ball(2), "c": ball(3)}, limit=1)
    assert (
        not r["complete"] and len(r["inspections"]) == 1 and r["missing_seats"] is None
    )
    with pytest.raises(ValueError):
        m.changes(r, r)


def test_v1041_rework():
    scene = {"a": box(), "b": g.pose(box(), (1, 0, 0)), "c": g.pose(box(), (5, 0, 0))}
    r = m.rework(scene, {"b": {"offset": (3, 0, 0)}})
    assert r["delta"]["introduced"] == [("b", "c")] and r["delta"]["resolved"] == [
        ("a", "b")
    ]


def test_v1042_payload():
    s = box()
    r = m.payload({"a": s, "b": g.pose(s, (8, 0, 0))}, {"a": 1000, "b": 1000})
    assert r["center_mm"] == approx([5, 1, 1])
    assert r["inertia_kg_mm2"][2][2] == approx(r["kg"] * (16 + 2 / 3))


def test_v1043_support():
    load = m.payload({"a": box()}, {"a": 1000})
    r = m.reaction(load, (2, 5))
    assert (
        r["uplift"]
        and r["right_N"] < 0
        and r["left_N"] + r["right_N"] == approx(load["kg"] * 9.80665)
    )


def test_v1044_bom(panel):
    recipe = job(panel)
    s, _ = g.read_step(panel)
    bodies = io.bind(Scene(recipe["scene"]), {"plate": s})
    assert g.bounds(bodies["two"]) == approx([-10, -15, 8, 10, 15, 12])
    recipe["scene"]["parts"][0]["unit"] = "mm"
    with pytest.raises(ValueError):
        io.bind(Scene(recipe["scene"]), {"plate": s})


def test_v1045_reinspection(panel):
    spec = job(panel)
    r = io.job_body(panel.parent, spec)
    assert not r["check"]["issues"] and len(r["correction"]["after"]["issues"]) == 1
    assert r["routes"]["two"]["stops"][0]["elapsed_s"] == approx(3 / 8)
    spec["files"]["plate"]["sha256"] = "f" * 64
    with pytest.raises(ValueError):
        io.job_body(panel.parent, spec)


def test_v1046_false_positive(panel):
    s, _ = g.read_step(panel)
    r, _ = io.gauge_study(s, 4, 2, 5)
    assert r["selected"]["radius"] == approx(5) and r["rejected_box_pairs"] == [
        ["body", "gauge"]
    ]
    assert r["first_contact_s"] == approx(2.5) and r["overlap_mm3"] > 0


def test_v1047_contour(ring):
    data = io.contour_csv(g.section(ring, (0, 0, 2))).decode().splitlines()
    assert data[0] == "edge,station,x_mm,y_mm,z_mm" and len(data) == 99
    assert all(
        6 - 1e-6 <= math.hypot(*map(float, row.split(",")[2:4])) <= 10 + 1e-6
        for row in data[1:]
    )


def test_v1048_edition(panel, tmp_path, capsys):
    other = tmp_path / "edition.stp"
    write_step(
        {"kind": "plate", "thickness": 4, "hole_diameter": 2},
        (30, 20, 6, [(10, 0), (-10, 0)]),
        other,
    )
    cli.main(["compare", str(panel), str(other)])
    result = json.loads(capsys.readouterr().out)
    assert (
        result["changes"]["delta_mm3"] == approx(-44 * math.pi)
        and result["source_sha256"] != result["revised_sha256"]
    )


def test_v1049_archive(panel, tmp_path):
    folder = tmp_path.resolve() / "bundle"
    spec = {"radius": 4, "shift": 2, "duration": 1, "face": None}
    r = io.publish(panel, spec, folder)
    with pytest.raises(ValueError):
        io.publish(panel, spec, folder)
    (folder / "section.csv").write_bytes(b"stale")
    with pytest.raises(ValueError):
        io.replay(panel, folder, r["pin"])


def test_v1050_replay(panel, tmp_path):
    folder = tmp_path.resolve() / "bundle"
    r = io.publish(
        panel, {"radius": 4.0, "shift": 2.0, "duration": 1.0, "face": None}, folder
    )
    p = subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "tools.cg_precision_stage",
            "replay",
            str(panel),
            str(folder),
            "--pin",
            r["pin"],
        ],
        capture_output=True,
        check=True,
        text=True,
        timeout=30,
    )
    out = json.loads(p.stdout)
    assert (
        out["matched"]
        and out["source_sha256"] == sha(panel)
        and out["signed_off"] is False
    )
