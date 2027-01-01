import base64
import json
import shutil

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from frametrace import cg_board
from frametrace import cg_gate as gate
from frametrace import cg_proof as proof
from frametrace import cg_render as render
from frametrace.app import create_app
from frametrace.fusion import reuse_cycles_cache, sha, shutter_for
from tools import cg_pickups, cg_room


def test_production(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    items = cg_board.production_catalog()
    assert [x["id"] for x in items] == list(range(651, 751))
    assert items[0]["version"] == "23.0.0" and items[-1]["version"] == "24.49.0"
    with TestClient(create_app(tmp_path / "project")) as api:
        assert api.get("/api/cg/production").json() == items
        assert (
            api.get(
                "/api/cg/production", headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )
    shutil.copytree(cg_board.DOCS, tmp_path / "docs")
    p = tmp_path / "docs/gates.md"
    p.write_text(p.read_text().replace("| 735 |", "| 736 |"))
    with pytest.raises(ValueError):
        cg_board.production_catalog(tmp_path / "docs")


def test_shutter():
    for i in [240, 480, 720, 960, 1200]:
        assert not reuse_cycles_cache([i - 2, i - 1, i])
        assert not reuse_cycles_cache([i + 1, i + 2])
        assert shutter_for(i) == shutter_for(i + 1) == 0
        assert reuse_cycles_cache([i - 2, i - 1])
    assert not reuse_cycles_cache([1, 2])
    assert reuse_cycles_cache([1439, 1440]) and shutter_for(1440) == 0.36
    with pytest.raises(ValueError):
        reuse_cycles_cache([0, 1])


def packets():
    return {
        "streams": [
            {
                "width": 3840,
                "height": 2160,
                "pix_fmt": "yuv444p10le",
                "color_space": "bt709",
                "r_frame_rate": "24/1",
            }
        ],
        "packets": [{"pts_time": i / 24, "duration_time": 1 / 24} for i in range(3)],
    }


@pytest.mark.parametrize(
    "key,v",
    [
        ("duration_time", 0),
        ("pts_time", "nan"),
        ("pts_time", 0.04),
        ("duration_time", "inf"),
    ],
)
def test_packets(key, v):
    data = packets()
    proof.check_packets(data, 3)
    data["packets"][0][key] = v
    with pytest.raises(ValueError):
        proof.check_packets(data, 3)


def test_media():
    d = packets()
    with pytest.raises(ValueError):
        proof.check_packets(d, 4)
    d["streams"][0]["pix_fmt"] = "yuv420p"
    with pytest.raises(ValueError):
        proof.check_packets(d, 3)


def test_measure():
    np = pytest.importorskip("numpy")
    pattern = np.indices((126, 224)).sum(axis=0) % 2 * 150 + 40
    flat = np.full((126, 224), 112)
    raw = np.array([pattern, pattern, flat, flat * 0, flat * 0 + 255], dtype="uint8")
    rows = [{"frame": x, "luma": 115} for x in [237, 238, 239, 240, 241]]
    a, b, c, d, e = proof.measure(raw.tobytes(), rows)
    assert not a["flags"] and b["flags"] == ["缩略图重复"]
    assert "细节骤降" in c["flags"]
    assert {"暗部或高光占比", "曝光跳变", "镜内跳变", "亮度偏离原帧"} == set(d["flags"])
    assert e["motion"] is None and "镜内跳变" not in e["flags"]
    with pytest.raises(ValueError):
        proof.measure(raw.tobytes(), rows[:-1])


@pytest.fixture
def room(tmp_path):
    q = tmp_path / "queue"
    project = tmp_path / "source"
    root = tmp_path / "room"
    folder = root / "review/first"
    q.mkdir()
    folder.mkdir(parents=True)
    scene = project / "work/湿磨装配-材质细化.blend"
    for name in [
        scene,
        project / "work/preview/frames.json",
        project / "physics/input.json",
    ]:
        name.parent.mkdir(parents=True, exist_ok=True)
        name.write_text("fixture")
    cfg = render.recipe(scene, project, sha(scene), "uhd", 1, 1440, 3)
    render.write(q / "plan.json", cfg)
    render.write(
        q / "status.json", {"job": cfg["job"], "requested": 1440, "verified": 3}
    )
    clip = q / "0001-0003.mp4"
    clip.write_bytes(b"unit test only")
    video = folder / "cycles.mp4"
    video.write_bytes(b"proxy test fixture")
    rows = [
        {
            "frame": i,
            "seconds": 12,
            "job": cfg["job"],
            "camera": "floor",
            "engine": "CYCLES",
            "width": 3840,
            "spp_limit": 32,
            "lens_mm": 45,
            "focus_m": 15,
            "fstop": 3.4,
            "pixel": render.digest(i),
            "luma": 115,
            "shutter": shutter_for(i),
        }
        for i in range(1, 4)
    ]
    data = {
        "job": cfg["job"],
        "source": rows,
        "clip": {"decoded": 3, "sha256": sha(clip), "luma_mae": [1, 2, 3]},
    }
    render.write(clip.with_suffix(".json"), data | {"digest": render.digest(data)})
    frames = [
        {
            "frame": i,
            "flags": [],
            "black_pct": 0.0,
            "white_pct": 0.0,
            "motion": 2.0,
            "luma": 115,
            "edge": 2,
        }
        for i in range(1, 4)
    ]
    rpt = proof.summary(cfg, rows, frames, [(clip.name, sha(clip))])
    rpt.update(proxy={"decoded": 3, "sha256": sha(video)})
    render.write(folder / "proof.json", rpt)
    for part in gate.MODULES:
        (root / part).mkdir()
        render.write(
            root / part / "summary.json",
            {
                "title": "</script>",
                "metrics": {"X": 0},
                "pending": ["独立验收"],
                "signed_off": False,
            },
        )
    return root, folder, q, project


def test_integrity(room):
    root, f, q, project = room
    bundle, rpt = cg_room.rebuild(*room)
    assert bundle["signed_off"] is False and "全片未齐" in bundle["pending"]
    assert rpt["pending"][-1] in bundle["pending"]
    html = cg_room.publish(root, f, bundle, rpt).read_text()
    assert html.count("</script>") == 1 and "window.ftRoom" in html
    env = render.read(root / "packet.json")
    assert json.loads(env["scope"])["movie"] == sha(f / "cycles.mp4")
    with pytest.raises(ValueError):
        gate.envelope(bundle | {"frame_count": 42}, rpt)
    with pytest.raises(ValueError):
        gate.envelope(bundle, rpt | {"pending": []})
    with pytest.raises(ValueError):
        proof.prefix(q, proof.plan_for(q, project), 2)
    with pytest.raises(ValueError):
        proof.prefix(q, proof.plan_for(q, project), 6)
    (project / "physics/input.json").write_text("changed")
    with pytest.raises(ValueError):
        cg_room.rebuild(*room)


@pytest.mark.parametrize("name", ["source", "proxy", "clip", "module", "shot", "hash"])
def test_replacement(room, name):
    root, f, q, project = room
    _pkg, rep = cg_room.rebuild(*room)
    if name == "source":
        rec = proof.prefix(q, proof.plan_for(q, project))[0][0]
        with pytest.raises(ValueError):
            proof.verify_source(
                rec | {"camera": "motor"}, render.read(q / "plan.json"), set()
            )
        with pytest.raises(ValueError):
            proof.verify_source(rec, render.read(q / "plan.json"), {rec["pixel"]})
        return
    if name == "proxy":
        (f / "cycles.mp4").write_bytes(b"other")
    if name == "clip":
        (q / "0001-0003.mp4").write_bytes(b"other")
    if name == "module":
        render.write(root / "physics/summary.json", {"signed_off": True})
    if name == "shot":
        rep["shots"][0]["count"] = 1
        render.write(f / "proof.json", rep)
    if name == "hash":
        render.write(f / "proof.json", rep | {"clip_list_sha256": "0" * 64})
    with pytest.raises(ValueError):
        cg_room.rebuild(*room)


def test_drafts(room):
    doc, _ = cg_room.rebuild(*room)
    draft = {
        "packet": doc["id"],
        "role": "director",
        "reviewer": "d",
        "decision": "revise",
        "notes": "mark",
        "frames": [{"frame": 1, "note": "glitch"}],
    }
    assert gate.role_review(draft, doc, "director") == draft
    for bad in [
        {"decision": "approve"},
        {"reviewer": 2},
        {"notes": " "},
        {"packet": "bad"},
        {"role": "customer"},
        {"frames": [{"frame": 4, "note": "late"}]},
        {"frames": [{"frame": True, "note": "bad"}]},
    ]:
        with pytest.raises(ValueError):
            gate.role_review(draft | bad, doc, "director")
    with pytest.raises(ValueError):
        json.loads('{"role":"x","role":"y"}', object_pairs_hook=gate.unique)


def test_detached(room, tmp_path):
    doc, _ = cg_room.rebuild(*room)
    keys = {k: Ed25519PrivateKey.generate() for k in gate.ROLES}
    roster = {
        k: {
            "reviewer": k,
            "key": base64.b64encode(v.public_key().public_bytes_raw()).decode(),
        }
        for k, v in keys.items()
    }
    data = json.dumps(
        {
            "packet": doc["id"],
            "role": "director",
            "reviewer": "director",
            "decision": "hold",
            "notes": "testing only",
            "frames": [],
        }
    ).encode()
    (tmp_path / "director.json").write_bytes(data)
    with pytest.raises(ValueError):
        gate.verify_reviews(doc, tmp_path, roster)
    (tmp_path / "director.sig").write_bytes(keys["director"].sign(data))
    result = gate.verify_reviews(doc, tmp_path, roster)
    assert (
        result["absent"] == ["industrial", "customer"]
        and not result["signed_off"]
        and not result["all_three_approved"]
    )
    with pytest.raises(ValueError):
        gate.verify_reviews(doc, tmp_path, roster | {"customer": roster["director"]})
    (tmp_path / "director.json").write_bytes(data + b" ")
    with pytest.raises(ValueError):
        gate.verify_reviews(doc, tmp_path, roster)


def test_pickups():
    records = [{"frame": i, "shutter": shutter_for(i)} for i in [238, 239, 240]]
    checks = [
        {"flags": [], "motion": 3, "luma": 100, "frame": r["frame"]} for r in records
    ]
    checks[-1].update(luma=72, motion=33, flags=["flash"])
    assert cg_pickups.inspect_cut(records, checks, 240)["flags"] == ["flash"]
    with pytest.raises(ValueError):
        cg_pickups.inspect_cut(records, checks[:1], 240)
    records[-1]["shutter"] = 0.36
    with pytest.raises(ValueError):
        cg_pickups.inspect_cut(records, checks, 240)


def test_native_resolution_tiles():
    from frametrace.cg_cutcheck import tile_delta

    np = pytest.importorskip("numpy")
    a = np.full((27, 48), 700, dtype="<u2")
    b = a.copy()
    assert not tile_delta(a, b)["review"]
    b[6:9, 9:12] = 32
    out = tile_delta(a, b)
    assert out["review"] and out["tiles"] == [{"x": 9, "y": 6, "mean_change": -668.0}]
    assert 0 < out["pct_at_least_128"] < 1
    for wrong in (b.astype("uint8"), b[:10], b + 1024):
        with pytest.raises(ValueError):
            tile_delta(a, wrong)


def test_no_rescue_on_active_or_untrusted_master(room, tmp_path):
    root, _f, q, project = room
    cfg = proof.plan_for(q, project)
    with pytest.raises(ValueError, match="主任务未完成"):
        cg_pickups.review(q, project, root, 1440, {240: tmp_path})
    video = q / "assembly.mp4"
    video.write_bytes(b"receipt guard")
    state = {
        "state": "assembled",
        "verified": 1440,
        "requested": 1440,
        "job": cfg["job"],
        "film": {"sha256": sha(video)},
    }
    render.write(q / "status.json", state)
    cg_pickups.require_finished(q, cfg, 1440)
    with pytest.raises(ValueError):
        cg_pickups.require_finished(q, cfg, 240)
    video.write_bytes(b"changed")
    with pytest.raises(ValueError):
        cg_pickups.require_finished(q, cfg, 1440)


def test_native_receipt_bound_to_movie(room):
    root, f, q, project = room
    plan = proof.plan_for(q, project)
    before = gate.packet(root, f, plan)
    with pytest.raises(ValueError):
        gate.packet(root, f, plan, [{"frame": 4, "review": True}])
    after = gate.packet(root, f, plan, [{"frame": 3, "review": True}])
    assert before["id"] != after["id"] and after["issues"] == [3]


def test_pickup_checks_candidate_and_context(room, monkeypatch, tmp_path):
    root, _f, q, project = room
    plan = proof.plan_for(q, project)
    shutter = shutter_for
    rows, clips = proof.prefix(q, plan)
    span = [
        row | {"frame": idx, "shutter": shutter(idx), "exposure": -1.47}
        for idx, row in enumerate(rows, 238)
    ]
    patch = render.recipe(
        project / "work/湿磨装配-材质细化.blend",
        project,
        plan["blend"],
        "uhd",
        238,
        240,
        3,
    )
    folder = tmp_path / "patch"
    folder.mkdir()
    render.write(folder / "plan.json", patch)
    render.write(
        folder / "status.json",
        {"state": "assembled", "verified": 3, "job": patch["job"]},
    )
    monkeypatch.setattr(cg_pickups, "require_finished", lambda *args: None)
    monkeypatch.setattr(
        cg_pickups, "plan_for", lambda *args: plan | {"ranges": [[238, 240]]}
    )
    monkeypatch.setattr(
        cg_pickups,
        "prefix",
        lambda *args: ([None] * 237 + span, [("0238-0240.mp4", clips[0][1])]),
    )
    monkeypatch.setattr(cg_pickups, "decode", lambda *args: None)
    monkeypatch.setattr(
        cg_pickups,
        "measure",
        lambda raw, group: [dict(r, flags=[], motion=1) for r in group],
    )
    monkeypatch.setattr(cg_pickups, "native_tail", lambda *args: {"review": False})
    corrected = [r | {"job": patch["job"], "persistent": False} for r in span]
    monkeypatch.setattr(
        cg_pickups,
        "receipt",
        lambda *args: {"source": corrected, "clip": {"sha256": "b" * 64}},
    )
    report, selected = cg_pickups.review(q, project, root, 1440, {240: folder})
    assert not report["signed_off"] and selected == [
        (folder / "0238-0240.mp4", "b" * 64)
    ]
    for attrs in [
        {"persistent": True},
        {"lens_mm": 33},
        {"luma": 81},
        {"camera": "motor"},
    ]:
        orig = corrected[0]
        corrected[0] = orig | attrs
        with pytest.raises(ValueError):
            cg_pickups.review(q, project, root, 1440, {240: folder})
        corrected[0] = orig
    monkeypatch.setattr(cg_pickups, "native_tail", lambda *args: {"review": True})
    with pytest.raises(ValueError):
        cg_pickups.review(q, project, root, 1440, {240: folder})


def test_source_precheck(tmp_path):
    from tools.cg_origins import inspect

    src = tmp_path / "unbound.blend"
    src.write_bytes(b"original")
    dest = tmp_path / "scene.blend"
    dest.write_bytes(b"already bound")
    rec = tmp_path / "settings.json"
    render.write(rec, {"kind": "mill", "source_sha256": sha(src)})
    assert inspect(rec, src, "mill") == "matched"
    assert inspect(rec, dest, "mill") == "derived"
    assert inspect(rec, None, "mill") == "missing"
    wrong = tmp_path / "moved.blend"
    wrong.write_bytes(b"other")
    assert inspect(rec, wrong, "mill") == "mismatch"
    symlink = tmp_path / "link.blend"
    symlink.symlink_to(src)
    assert inspect(rec, symlink, "mill") == "invalid"
    with pytest.raises(ValueError):
        inspect(rec, src, "turbine")
