"""Focused cross-checks of previous workshop tickets, offline only."""

import csv
import io
import json
import math
import zipfile
from copy import deepcopy
from types import SimpleNamespace

import pytest

from frametrace import cad
from frametrace.industrial_review import examples, run
from frametrace.production import defaults
from frametrace.projects import sample
from frametrace.studio_ops import n026, n053, n073, n074, n075, n076, n086, v208


def exercise_flow(path):
    ctx = SimpleNamespace(out=path)
    d = deepcopy(defaults(n026.SPEC))
    d["ports"][0]["axis"] = [1, 0]
    d["ports"][1]["axis"] = [-1, 0]
    d["routes"][0]["serial"] = "A01"
    d["routes"].append(dict(d["routes"][0], shot="S04"))
    out = n026.run(ctx, d)
    assert len(out["rows"]) == 2
    faults = {}
    for tag in ("identity", "inlet", "outlet", "wall", "diagonal"):
        bad = deepcopy(d)
        if tag == "identity":
            bad["routes"][1]["serial"] = "A02"
        if tag == "inlet":
            bad["ports"][1]["axis"] = [1, 0]
        if tag == "outlet":
            bad["ports"][0]["axis"] = [-1, 0]
        if tag == "wall":
            bad["walls"][0]["bounds"] = [37, 0, 42, 15]
        if tag == "diagonal":
            bad["routes"][0]["vector"] = [1, 0.1]
        with pytest.raises(ValueError) as e:
            n026.run(ctx, bad)
        faults[tag] = str(e.value)
    return faults


def elbow_reference():
    """Independent OCCT witness for a 90 degree pipe bend outside n026's scope."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeTorus
    from OCP.gp import gp_Pnt
    from OCP.GProp import GProp_GProps

    def torus(r):
        return BRepPrimAPI_MakeTorus(30.0, r, math.pi / 2).Shape()

    def volume(s):
        assert BRepCheck_Analyzer(s).IsValid()
        props = GProp_GProps()
        BRepGProp.VolumeProperties_s(s, props)
        return props.Mass()

    shape = BRepAlgoAPI_Cut(torus(4.0), torus(3.0)).Shape()
    expected = 15 * math.pi * math.pi * (16 - 9)
    solid = volume(shape)
    assert abs(solid - expected) < 1e-6
    tests = []
    for x in (10, 15, 20, 30):
        wall = BRepPrimAPI_MakeBox(gp_Pnt(x, x, -8), 4.0, 4.0, 16.0).Shape()
        op = BRepAlgoAPI_Common(shape, wall)
        assert op.IsDone()
        tests.append(volume(op.Shape()))
    assert tests[0] == tests[3] == 0 and 0 < tests[1] < tests[2]
    return {
        "analytic": expected,
        "solid": solid,
        "intersection_mm3": tests,
        "n026_handles_bends": False,
    }


def test_T051_port_serial_axis_walls_and_elbow(tmp_path):
    assert len(exercise_flow(tmp_path)) == 5
    elbow_reference()


def analytic():
    samples = []
    for a in (0, 0.25, 0.75, 1.25, 1.7, 1.85):
        for half in (0, 2.5, 7):
            for clearance in (0, 0.5):
                # Sphere translating in Z past a Y-aligned capsule.
                # Delta x is fixed. The perpendicular foot stays inside the capsule.
                d = examples()[26]
                d["bodies"][0]["half_length_mm"] = 0
                d["bodies"][1]["half_length_mm"] = half
                d["clearance_mm"] = clearance
                d["resolution_frames"] = 0.0001
                for key in d["keys"]:
                    key["poses"]["A"]["centre_mm"][0] = a
                true = 10 - math.sqrt((2 + clearance) ** 2 - a * a)
                result = run(26, d)
                lo, hi = result["first_violation_bracket"]
                assert lo <= true <= hi and not result["ok"]
                assert not any(
                    start < true < end
                    for start, end, _ in result["separated_intervals"]
                )
                samples.append(
                    {
                        "offset_mm": a,
                        "half_mm": half,
                        "clearance_mm": clearance,
                        "exact": true,
                        "lo": lo,
                        "hi": hi,
                    }
                )
    d = examples()[26]
    for b in d["bodies"]:
        b["half_length_mm"] = 0
    for key in d["keys"]:
        key["poses"]["A"]["centre_mm"][0] = 2.0
    touching = run(26, d)
    assert not touching["ok"] and not touching["witness"] and touching["unresolved"]
    return samples


def test_T078_first_contact_bracket_vs_closed_form():
    samples = analytic()
    assert len(samples) == 36
    assert max(r["hi"] - r["lo"] for r in samples) < 0.002


def studio(root):
    project = sample("flange")
    ctx = SimpleNamespace(
        project=project, root=root, report=cad.build(project.params, root)
    )
    results = {}
    ctx.latest = results.get
    ctx.file = lambda op, name: root / op / name

    def job(op, **kwargs):
        k = op.__name__.split(".")[-1]
        ctx.out = root / k
        ctx.out.mkdir(exist_ok=True)
        results[k] = op.run(ctx, defaults(op.SPEC) | kwargs)
        return results[k]["data"]

    keys = deepcopy(n053.KEYS)
    keys[1]["cut"] = True
    job(n053, keys=keys)
    job(n073, sensor=24, shift=[12, -55, 30])
    job(n074, width="1920")
    job(n075, name="Pilot", mesh=True)
    return job, results


def measure_exchange(root):
    job, results = studio(root)
    with zipfile.ZipFile(root / "n075" / "handoff.zip") as z:
        assert z.testzip() is None
        data = json.loads(z.read("sequencer.json"))
        assert z.read("model.glb") == (root / "model.glb").read_bytes()
        assert not data["execute"] and not data["verified"]
        assert data["queue"]["format"] == "EXR"
        assert len(data["sequence"]) == 2
        assert data["sequence"][0]["end_exclusive"] == data["sequence"][1]["start"]
        assert data["sequence"][1]["source_frame"] == 36
        assert (
            len(list(csv.DictReader(io.StringIO(z.read("cine-camera.csv").decode()))))
            == 72
        )
        keypoints = json.loads(z.read("projection.json"))
        assert len(keypoints) == 1728
    return job, data, keypoints, results


def test_T149_build_read_back_disabled_package(tmp_path):
    _job, sequence, _rows, results = measure_exchange(tmp_path)
    assert results["n075"]["data"]["ue_verified"] is False
    assert sequence["queue"]["resolution"] == [1920, 1080]


def no_engine(job, results):
    receipt = job(n076, csv=None)
    assert receipt["count"] == 0 and receipt["failed"] == 0
    assert "仅数学" in receipt["status"] and not receipt["ue_verified"]
    assert all(not results[k]["data"]["ue_verified"] for k in ("n074", "n075", "n076"))
    return receipt


def test_T148_no_engine_is_not_approved(tmp_path):
    job, results = studio(tmp_path)
    no_engine(job, results)
    results["n053"]["data"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        job(n076, csv=None)


def readback(job, rows):
    def dump(samples):
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["frame", "point", "x", "y"])
        for r in samples:
            writer.writerow([r["frame"], r["point"], *r["xy"]])
        return buf.getvalue().encode()

    synthetic = job(n076, csv=dump(rows), receipt="offline-calculator")
    assert not synthetic["ue_verified"] and synthetic["failed"] == 0
    altered = deepcopy(rows)
    altered[72]["xy"][1] += 1.25
    mismatch = job(n076, csv=dump(altered), receipt="injected-pixel-error")
    assert not mismatch["ue_verified"] and mismatch["failed"] == 1
    with pytest.raises(ValueError):
        job(n076, csv=dump(rows[:-1]), receipt="incomplete")
    with pytest.raises(ValueError):
        job(n076, csv=dump(rows + [rows[-1]]), receipt="repeated")
    return {
        "mathematical_fixture": synthetic,
        "injected_delta": mismatch,
        "engine_invoked": False,
    }


def test_T151_contract_fault_not_engine_receipt(tmp_path):
    job, _data, samples, _results = measure_exchange(tmp_path)
    readback(job, samples)


def scenery(root):
    rough = (root / "rough.glb").read_bytes()
    final = (root / "repaired.glb").read_bytes()
    c = SimpleNamespace(out=root)
    args = {
        "source": "LOCAL-DIAGNOSTIC",
        "ticket": "NOT-A-LICENSE",
        "span": 60,
        "rough": rough,
        "final": final,
        "tolerance": 0.001,
    }
    original = v208.inventory(rough, 1000)
    fixed = v208.inventory(final, 1000)
    out = n086.run(c, args)
    assert not out["data"]["engineering"]
    assert out["data"]["delta_mm"] < 0.001
    assert (root / "candidate.glb").read_bytes() == final
    for error in (
        {"span": 60.005},
        {"final": rough},
        {"source": ""},
        {"ticket": ""},
        {"rough": final, "final": rough},
    ):
        with pytest.raises(ValueError):
            n086.run(c, args | error)
        assert (root / "candidate.glb").read_bytes() == final
    return {
        "original": original,
        "fixed": fixed,
        "scenery": out,
        "tripo_order": False,
        "real_license": False,
    }


def highlight(plate, box):
    from PIL import ImageStat

    from frametrace.media_next import examples as fixtures
    from frametrace.media_next import run as media
    from frametrace.media_next.examples import b64
    from frametrace.power_review.common import png

    original = b64(png(plate))
    bright = plate.copy()
    bright.paste("white", tuple(box))
    clipped = b64(png(bright))
    d = fixtures()[68]
    d.update(
        reference=original,
        protect=box,
        count=4,
        frames=[original, clipped, clipped, original],
        revisit=original,
        motion=False,
    )
    r = media(68, d)
    assert r["state"] == "blocked" and [row["frame"] for row in r["hits"]] == [1, 2]
    mean = ImageStat.Stat(plate.crop(box)).mean
    d = fixtures()[66]
    d["proxy"]["png"] = original
    d["return"]["png"] = clipped
    d["chart"] = [{"box": box, "rgb": [round(x) for x in mean]}]
    d["locks"] = {"reading": box}
    q = media(66, d)
    assert q["hits"] == ["reading"] and q["active"] == "proxy" and q["errors"][0] > 1
    d["return"]["png"] = original
    valid = media(66, d)
    assert not valid["hits"] and valid["state"] == "review"
    return {
        "reference_rgb": mean,
        "flash_delta": q["errors"][0],
        "hits": r["hits"],
        "device_profile_verified": False,
    }


def test_T083_glare_readout_and_color():
    from PIL import Image

    mat = Image.new("RGB", (128, 72), (24, 64, 96))
    mat.paste((77, 190, 120), (48, 30, 80, 42))
    r = highlight(mat, [48, 30, 80, 42])
    assert r["flash_delta"] == 178


def check_views(directory):
    from PIL import Image

    views = json.loads((directory / "views.json").read_text())
    assert set(views) == {"whole", "detail", "top", "macro"}
    assert {v["pick"] for v in views.values()} == {"Pilot.bar"}
    assert views["top"]["kind"] == "ORTHO"
    summary = {}
    for k, v in views.items():
        assert v["error_px"] < 0.01 and v["error_mm"] < 0.001
        assert math.dist(v["origin"], v["hit"]) == pytest.approx(v["focus_m"])
        with Image.open(directory / (k + ".png")) as frame:
            assert frame.size == (384, 240)
            summary[k] = highlight(frame, [186, 114, 198, 126])
    return summary


def test_T084_scale_and_camera_pins():
    from frametrace.asset_review import examples as asset_examples
    from frametrace.asset_review import run as asset_run

    d = asset_examples()[27]
    before = asset_run(27, d)
    assert before["max_px"] < 1e-6
    for i in range(8):
        bad = deepcopy(d)
        bad["observations"][i]["points"][0]["xy"][0] += 3
        check = asset_run(27, bad)
        assert check["issues"] and not check["ue"]["rail"]


def test_T107_ray_reprojection_from_two_rails():
    from frametrace.studio_ops import v300

    params = sample("flange").params
    point = v300.anchor(params, 1)
    for mode in ("匀速", "柔和停靠"):
        rail = n053.make(params, n053.KEYS, mode)
        for row in rail["track"]:
            x, y = v300.project(row, point)
            forward, right, up = v300.basis(row)
            ray = [
                f + (r * (x - 0.5) + u * (0.5 - y) * 9 / 16) * 36 / row["lens"]
                for f, r, u in zip(forward, right, up, strict=True)
            ]
            t = (point[2] - row["eye"][2]) / ray[2]
            restored = [v + t * d for v, d in zip(row["eye"], ray, strict=True)]
            assert math.dist(restored, point) < 1e-5


def test_T172_candidate_remains_visual_only(tmp_path):
    from frametrace.studio_ops import v204

    c = SimpleNamespace(out=tmp_path)
    for k, span in (("rough", 66), ("repaired", 60)):
        v204.run(c, {"steps": [{"D": 30, "L": span}], "hole": 0})
        (tmp_path / (k + ".glb")).write_bytes((tmp_path / "shaft.glb").read_bytes())
    scenery(tmp_path)
