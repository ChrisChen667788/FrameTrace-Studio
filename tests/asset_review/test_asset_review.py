import io
import subprocess
from copy import deepcopy
from types import SimpleNamespace

import pytest
from PIL import Image

from frametrace.asset_review import examples, run
from frametrace.production import fingerprint
from frametrace.studio_ops import n087


def test_27_increment():
    d = examples()[27]
    r = run(27, d)
    assert (
        len(r["landmarks"]) == 24 and r["max_px"] < 1e-6 and len(r["ue"]["rail"]) == 8
    )
    d["observations"][7]["points"][0]["xy"][0] += 2
    assert run(27, d)["state"] == "review"


def test_27_negative():
    d = examples()[27]
    d["events"]["cutaway"][0]["part"] = "wrong"
    d["observations"][7]["points"][0]["xy"][0] += 2.01
    r = run(27, d)
    assert len(r["issues"]) == 2 and not r["ue"]["rail"]
    d["cameras"][0]["matrix"][0][0] = -1
    with pytest.raises(ValueError):
        run(27, d)


def test_27_rollback():
    d = examples()[27]
    before = run(27, d)
    lost = d["observations"].pop()
    assert not run(27, d)["ue"]["rail"]
    d["observations"].append(lost)
    assert run(27, d) == before


def test_28_increment(tmp_path):
    def video(color):
        path = tmp_path / (color + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=128x64:d=2:r=30",
                "-c:v",
                "libx264",
                str(path),
            ],
            check=True,
        )
        return path.read_bytes()

    mask = Image.new("L", (128, 64))
    mask.paste(255, (0, 0, 20, 64))
    buf = io.BytesIO()
    mask.save(buf, "PNG")
    receipt = n087.run(
        SimpleNamespace(out=tmp_path),
        {
            "source": video("green"),
            "candidate": video("blue"),
            "mask": buf.getvalue(),
            "review": "TEST",
            "channel": "offline",
            "tracks": [{"id": "A", "keys": [[0, 25, 0, 40, 40], [59, 60, 0, 75, 40]]}],
        },
    )["data"]
    d = examples()[28]
    d.update(readback=receipt, source_sha256=receipt["sha"]["source"])
    result = run(28, d)
    assert (
        result["state"] == "review"
        and result["windows"][0]["visible_frames"] == 16
        and receipt["changed"] == 58
    )
    d["source_sha256"] = "b" * 64
    assert run(28, d)["state"] == "blocked"


def test_28_negative():
    d = examples()[28]
    d["shots"][0]["occluded"].append(
        {"part": "rotor", "cause": "self", "start": 23, "end": 31}
    )
    r = run(28, d)
    assert r["windows"][0]["missing"] == [[26, 30]] and len(r["issues"]) == 2
    d["shots"][0]["occluded"][1]["start"] = 31
    with pytest.raises(ValueError):
        run(28, d)


def test_28_rollback():
    d = examples()[28]
    original = deepcopy(d)
    lost = d["shots"].pop()
    assert run(28, d)["windows"][0]["visible_frames"] == 12
    d["shots"].append(lost)
    assert d == original and not run(28, d)["windows"][0]["missing"]
    assert run(28, d)["state"] == "blocked"


def test_29_increment():
    d = examples()[29]
    d["library"].extend(
        dict(d["library"][0], id=f"A{i}", name=f"主轴{i}", request_sha256=f"{i:064x}")
        for i in range(2, 10001)
    )
    r = run(29, d)
    assert (
        r["candidates"] == ["A1"] and len(r["similar"]) == 8 and not r["submit_allowed"]
    )
    d["orders"] = [
        {"id": "J1", "state": "unknown", "request_sha256": d["request_sha256"]}
    ]
    assert run(29, d)["reconcile"] == ["J1"]


def test_29_negative():
    d = examples()[29]
    d["library"][0].update(until="2001-01-01", verified_sha256="d" * 64)
    d.update(usage="engineering", drawing_sha256="d" * 64)
    r = run(29, d)
    assert (
        not r["candidates"]
        and len(r["quarantine"][0]["issues"]) == 4
        and not r["generated_geometry_accepted"]
    )
    d["library"] *= 2
    with pytest.raises(ValueError):
        run(29, d)


def test_29_rollback():
    d = examples()[29]
    d["library"] = []
    d["quote"] = {
        "currency": "CNY",
        "until": "2035-01-01",
        "count": 3,
        "unit_minor": 5,
        "request_sha256": d["request_sha256"],
    }
    r = run(29, d)
    assert r["quote"]["upper_minor"] == 15 and not r["submit_allowed"]
    d["orders"] = [
        {"id": "J1", "state": "failed", "request_sha256": d["request_sha256"]}
    ]
    assert run(29, d)["quote"] is None and run(29, d)["route"] == "reconcile_existing"


def test_30_increment():
    d = examples()[30]
    r = run(30, d)
    assert (
        r["ready_for_review"]
        and not r["manufacturing_approved"]
        and not r["independent_acceptance"]
    )
    d["certificates"][0]["document"]["readings"][0]["measured_mm"] = 20.026
    d["certificates"][0]["sha256"] = fingerprint(d["certificates"][0]["document"])
    assert not run(30, d)["ready_for_review"]


def test_30_negative():
    d = examples()[30]
    for edits in (
        {"engineering_revision": "f" * 64},
        {"visual_reviewer": "ｒ1"},
        {"engineering_reviewer": "A1"},
        {"certificates": []},
    ):
        assert not run(30, {**d, **edits})["ready_for_review"]
    d["measurement"]["readings"][0]["uncertainty_mm"] = 0.1
    assert not run(30, d)["ready_for_review"]


def test_30_rollback():
    d = examples()[30]
    original = run(30, d)
    assert not run(30, dict(d, revoked=True))["ready_for_review"]
    assert run(30, d) == original


def test_surface_sample_rejects_front_hit_on_wrong_face():
    d = examples()[27]
    for marker in d["markers"]:
        marker["require_surface"] = True
    assert run(27, d)["state"] == "blocked"
    for row in d["observations"]:
        row["acquisition"] = {
            "lens_mm": 50,
            "sensor_mm": [36, 24],
            "clip": [0.1, 20],
            "focus": 1,
            "unit_m": 1,
            "shutter": 0.5,
            "fps": 24,
        }
        for point in row["points"]:
            point.update(
                surface="rotor",
                distance_to_sample=0,
                front_gap=0,
                depth=1,
                occluder=None,
            )
    assert run(27, d)["state"] == "review"
    d["observations"][3]["points"][0].update(
        surface="axis", distance_to_sample=0.1, front_gap=0.1, occluder="axis"
    )
    result = run(27, d)
    assert (
        result["state"] == "blocked"
        and result["ray_hits"][0]["object"] == "axis"
        and not result["ue"]["rail"]
    )
