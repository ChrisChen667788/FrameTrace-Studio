"""Trusted local fixtures, never customer approvals or independent measurements."""

import base64
import hashlib
import json
import struct
import time
from copy import deepcopy
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from frametrace import receipts
from frametrace.drawing_checks import examples, run
from frametrace.drawing_checks.drawings import signatures
from frametrace.industrial_review.common import digest


@pytest.mark.parametrize("n", sorted(examples()))
def test_contract(n):
    d = json.loads(json.dumps(examples()[n]))
    old = deepcopy(d)
    r = run(n, d)
    assert r["ok"] == (n != 60)
    assert not r["manufacturing_approved"] and not r["independent_acceptance"]
    json.dumps(r, allow_nan=False)
    with pytest.raises(ValueError):
        run(n, {})
    with pytest.raises(ValueError):
        run(n, dict(d, arbitrary=True))
    assert old == d and r == run(n, old)


def test_014_stale():
    d = examples()[14]
    assert run(14, d)["selected"] == ["rod", "H1"]
    d["current"]["parts"].reverse()
    assert run(14, d)["selected"] is None
    d["current"]["parts"].reverse()
    d["current"]["parts"][1]["material_ref"] = "Another"
    assert run(14, d)["stale"]
    d["current"]["parts"][1]["features"].clear()
    assert run(14, d)["stale"]
    d["current"] = deepcopy(d["old"])
    assert run(14, d)["ok"]


def test_031_migrate():
    d = examples()[31]
    assert run(31, d)["records"][1]["count"] == 1
    d["after"]["holes"][0].update(taper=1, diameter=0.79)
    d["after"]["origin"][2] = 0.03
    report = run(31, d)
    assert report["changed"] == ["H1"] and report["unsupported"]["after"] == [
        "H1.taper"
    ]
    assert "工程原点漂移" in report["issues"]


def _asset(kind, raw):
    return run(35, {"format": kind, "data_b64": base64.b64encode(raw).decode()})


def test_035_sources(tmp_path):
    from frametrace import cad, cad_kernel

    params = cad.defaults()
    path = tmp_path / "part.step"
    with cad._LOCK:
        cad_kernel.write_step(params, cad.features(params), path)
    r = _asset("step", path.read_bytes())
    assert r["units"] == ["mm"] and r["ok"] and r["quarantined"]
    raw = base64.b64decode(examples()[35]["data_b64"]).replace(
        b"END-ISO", b"#2=(LENGTH_UNIT() SI_UNIT($,.METRE.));END-ISO"
    )
    assert not _asset("step", raw)["ok"]
    g = json.dumps({"asset": {"version": "2.0"}, "images": [{"uri": "a.png"}]}).encode()
    g += b" " * (-len(g) % 4)
    glb = struct.pack("<4sIII4s", b"glTF", 2, len(g) + 20, len(g), b"JSON") + g
    x = _asset("glb", glb)
    assert x["links"] == ["images[0]"] and "a.png" not in str(x)
    with pytest.raises(ValueError):
        _asset("glb", glb[:-1])
    manifest = {
        "schema": "ft-blend-inventory/1",
        "system": "METRIC",
        "scale": 0.001,
        "references": [digest("local")],
        "scripts": 1,
        "drivers": 2,
    }
    native = _asset("blender-manifest", json.dumps(manifest).encode())
    assert native["quarantined"] and native["risks"] == ["scripts", "drivers"]


def test_057_titles():
    d = examples()[57]
    assert run(57, d)["metadata"] == {
        "drawing": "FT-205",
        "revision": "B",
        "projection": "first",
        "scale": "1:2",
        "unit": "mm",
    }
    conflict = run(57, {"text": d["text"] + " | 修订 C"})
    assert "revision" not in conflict["metadata"] and conflict["issues"] == ["revision"]
    english = run(
        57,
        {
            "text": "Drawing No. AB-32 | REV A | scale 1/5 | units cm | Projection third-angle"
        },
    )
    assert english["ok"] and english["metadata"]["projection"] == "third"


def test_058_roi():
    d = examples()[58]
    r = run(58, d)
    assert r["rotation_deg"] == pytest.approx(-5, abs=0.5)
    assert (
        r["original_sha256"]
        == hashlib.sha256(base64.b64decode(d["png_base64"])).hexdigest()
    )
    lo, hi = r["wilson_95"]
    assert lo < 11 / 12 < hi
    assert run(58, dict(d, score=0.7))["state"] == "unresolved"
    with pytest.raises(ValueError):
        run(58, dict(d, crop_px=[1, 1, 350, 100]))
    with pytest.raises(ValueError):
        run(58, dict(d, png_base64="AA=="))


def test_059_leader():
    d = examples()[59]
    q = run(59, d)["observations"][0]["measurements"]
    assert q == {
        "count": 2,
        "diameter_mm": 8,
        "fit": "H7",
        "tolerance_mm": 0.02,
        "depth_mm": 12,
    }
    d["views"][0]["marks"].append(
        {"id": "nearby", "centre_px": [150, 101], "radius_px": 12}
    )
    with pytest.raises(ValueError):
        run(59, d)


def test_060_detached(monkeypatch, tmp_path):
    d = examples()[60]
    assert not run(60, d)["released_candidate"]
    ctx = SimpleNamespace(pid="A", v=2, store=SimpleNamespace(root=tmp_path / "store"))
    payload = run(60, d)["payload"]
    people = []
    now = int(time.time())
    roles = {}
    for i, role in enumerate(("drawing-entry", "drawing-review")):
        key = Ed25519PrivateKey.generate()
        person = f"fixture{i}"
        people.append(
            dict(
                id=person,
                person=person,
                role=role,
                enabled=True,
                org="lab",
                public=key.public_key().public_bytes_raw().hex(),
                until=now + 172800,
                **{"from": now - 10},
            )
        )
        roles[role] = ["lab"]
        d["readings"][i]["signature"] = receipts.sign(payload, person, key, 1)
    path = tmp_path / "registry.json"

    def write():
        path.write_text(
            json.dumps({"project": "A", "keys": people, "organizations": roles})
        )
        path.chmod(0o600)

    write()
    monkeypatch.setenv("FT_TRUST_FILE", str(path))
    assert run(60, d)["released_candidate"] is None
    assert signatures(d, ctx)["released_candidate"]["diameter_mm"] == 8
    with pytest.raises(ValueError):
        signatures(dict(d, feature="H2"), ctx)
    people[1]["person"] = people[0]["person"]
    write()
    with pytest.raises(ValueError):
        signatures(d, ctx)
    d["readings"][0]["diameter_mm"] = 9
    assert signatures(d, ctx)["released_candidate"] is None


def test_061_drag():
    d = examples()[61]
    r = run(61, d)
    assert r["box"] == [1, 5, 45, 35]
    assert len(r["selected"]) == 1 and r["selected"][0]["delta"] == pytest.approx(0.1)
    assert len(r["selected"][0]["notes"]) == 2
    assert run(61, dict(d, page=2))["selected"][0]["id"] == "b"
    d["notes"][1]["row"] = "missing"
    with pytest.raises(ValueError):
        run(61, d)


def test_062_conflicts():
    d = examples()[62]
    d["views"][1].update(projection="third", label="2×Ø8 H7 深8")
    q = run(62, d)
    assert not q["ok"] and len(q["issues"]) == 4
    d["views"][1]["label"] = "2×Ø8 H7 ±0.02 通孔"
    assert "depth_mm 视图不一致" in run(62, d)["issues"]


def test_066_overlay():
    d = examples()[66]
    r = run(66, d)
    assert r["error_mm"] == pytest.approx(0.01)
    assert r["nominal"]["xy_px"] == pytest.approx([1056, 459])
    assert r["measured"]["xy_px"] == pytest.approx([1056, 458.946])
    assert not run(66, dict(d, tolerance_mm=0.001))["ok"]
    with pytest.raises(ValueError):
        run(66, dict(d, local_measured_mm=[1, 1, 1000]))


def test_070_cone():
    d = examples()[70]
    p = run(70, d)
    assert p["ok"] and max(q["peak_normal_mm"] for q in p["rings"]) < 1e-8
    d["station_mm"][1]["points_xy"][0][0] += 0.04
    assert run(70, d)["failed_z_mm"] == [10]
    for v in d["station_mm"][-1]["points_xy"]:
        v[0] += 0.05
    assert run(70, d)["tilt_deg"] > 0.05
    d["station_mm"][0]["points_xy"].reverse()
    with pytest.raises(ValueError):
        run(70, d)


def test_072_restore():
    d = examples()[72]
    assert len(run(72, d)["candidate"]["holes"]) == 2
    assert (
        run(72, dict(d, blocked_revisions=[d["archive_sha256"]]))["candidate"] is None
    )
    d["archive"]["holes"].pop(0)
    with pytest.raises(ValueError):
        run(72, d)
    d["archive_sha256"] = digest(d["archive"])
    q = run(72, d)
    assert not q["public_export"] and q["candidate"] is None


def test_082_marks():
    d = examples()[82]
    assert run(82, d)["reported_value"] == pytest.approx(70)
    with pytest.raises(ValueError):
        run(82, dict(d, pointer_px=[100, 199]))
    d["checks"][0]["value"] = 25
    assert run(82, d)["reported_value"] is None


def test_093_hierarchy():
    d = examples()[93]
    d["parts"][0]["status"] = "pending"
    q = run(93, d)
    assert q["pending"] == ["root", "rod"]
    assert q["parts"]["rod"]["world_mm"] == pytest.approx([10, 10, 0])
    d["parts"][1]["parent"] = "rod"
    with pytest.raises(ValueError):
        run(93, d)


def test_099_ruler():
    d = examples()[99]
    r = run(99, d)
    assert r["ticks"][2]["world_mm"] == pytest.approx([10, 19, 0])
    d["assembly"]["parts"][0]["angle_deg"] = 180
    assert run(99, d)["ticks"][2]["world_mm"] == pytest.approx([-9, 0, 0])
    with pytest.raises(ValueError):
        run(99, dict(d, direction=[0, 0, 1]))
