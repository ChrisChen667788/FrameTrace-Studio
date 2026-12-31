"""Native handoff orchestration. These synthetic tests do not claim a Blender run."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from frametrace import blend_bundle as pkg
from frametrace import blend_takeover as native
from frametrace import egress8
from frametrace.studio_ops import v301
from frametrace.workbench import checked, execute
from tools.reopen_blend import main

OPS = {"v301": v301}


def fixture_scene():
    cameras = []
    for i in range(8):
        cameras.append(
            {
                "lens": 62,
                "matrix": [[1, 0, 0, i]],
                "frame": i + 1,
                "name": f"FT_CAM_{i + 1:02d}",
                "projection": [[1.0]],
            }
        )
    return {
        "blender": "fake",
        "label": "FT-001",
        "cameras": cameras,
        "materials": ["Face"],
        "fonts": ["Bfont"],
        "lamps": ["Key"],
        "meshes": ["part"],
        "rail_sha256": "f" * 64,
        "external": [],
        "packed_sha256": {},
        "weak": [],
        "embedded": ["font:Bfont"],
        "frame_start": 1,
        "frame_end": 8,
    }


@pytest.fixture
def files():
    versions = {
        "schema": "frametrace.native/1",
        "blender": "fake",
        "worker_sha256": pkg.digest(native.SCRIPT.read_bytes()),
    }
    recipe = {
        "mesh_sha256": pkg.digest(b"mesh"),
        "track": [{"lens": 62} for _ in range(8)],
    }
    return {
        pkg.ROOT: b"fake-studio",
        "source.blend": b"fake-source",
        "model.glb": b"mesh",
        "recipe.json": pkg.encode(recipe),
        pkg.WORKER: native.SCRIPT.read_bytes(),
        "scene.json": pkg.encode(fixture_scene()),
        "versions.json": pkg.encode(versions),
    }


def submit(ctx, mode, raw=None, backup=None, consent=True):
    attachments = {}
    if raw is not None:
        attachments["archive"] = ("test.zip", raw)
    if backup is not None:
        attachments["backup"] = ("backup.zip", backup)
    return execute(
        ctx.store,
        ctx.pid,
        1,
        "v301",
        {"mode": mode, "label": "FT-002", "consent": consent},
        attachments,
        OPS,
    )


@pytest.fixture
def original(dbctx, files, monkeypatch):
    def build(ctx, params):
        raw, check, index = native.seal(files)
        return native.emit(
            ctx.out, files, raw, check, index, reopened=True, wrote=True
        ), check

    monkeypatch.setattr(native, "build_local", build)
    row = submit(dbctx, v301.BUILD)
    raw = checked(dbctx.store, row, native.ARCHIVE).read_bytes()
    return row, raw


def test_snapshot_and_recover_keep_receipt_bound(dbctx, original, monkeypatch):
    monkeypatch.setattr(
        native, "worker", lambda *a, **kw: pytest.fail("static audit launched Blender")
    )
    receipt, raw = original
    members = pkg.members(raw)
    removed = members.pop("model.glb")
    damaged = pkg.pack(members)
    out = submit(dbctx, v301.CHECK, damaged, consent=False)
    assert not out["result"]["data"]["reopened"]
    assert "model.glb" in out["result"]["summary"]
    assert {f["name"] for f in out["files"]} == {"receipt.json", "audit.json"}
    assert submit(dbctx, v301.EDIT, damaged)["result"]["data"]["state"] == "blocked"
    with pytest.raises(ValueError, match="内部交接"):
        submit(dbctx, v301.REPAIR, damaged, raw, False)
    with pytest.raises(ValueError, match="唯一"):
        submit(dbctx, v301.REPAIR, damaged, pkg.pack({"model.glb": b"another model"}))
    repaired = submit(
        dbctx, v301.REPAIR, damaged, pkg.pack({"found/older.glb": removed})
    )
    info = repaired["result"]["data"]
    assert info["restored"][0]["source"] == "found/older.glb"
    assert info["source_archive_sha256"] == pkg.digest(damaged)
    assert not info["reopened"]
    assert checked(dbctx.store, repaired, native.ARCHIVE).read_bytes() == raw
    assert checked(dbctx.store, receipt, native.ARCHIVE).read_bytes() == raw
    assert submit(dbctx, v301.CHECK, raw)["result"]["data"]["state"] == "review"


def test_substitution_not_executed(dbctx, original, files, monkeypatch):
    _, raw = original
    monkeypatch.setattr(
        native, "worker", lambda *a, **kw: pytest.fail("untrusted ZIP reached Blender")
    )
    files[pkg.ROOT] = b"new"
    spoofed, _, _ = native.seal(files)
    with pytest.raises(ValueError, match="生成回执"):
        submit(dbctx, v301.EDIT, spoofed)
    altered = pkg.pack({**pkg.members(raw), pkg.ROOT: b"altered"})
    assert submit(dbctx, v301.EDIT, altered)["result"]["data"]["state"] == "blocked"


def test_external_even_with_all_permissions_and_parent_withdrawal(
    dbctx, original, monkeypatch
):
    parent, raw = original
    child = submit(dbctx, v301.CHECK, raw)
    with dbctx.store.tx() as db:
        hashes, _ = egress8.sources(db, child)
        parents = db.execute(
            "select parents from derivation8 where rid=?", (child["rid"],)
        ).fetchone()[0]
    assert parent["rid"] in json.loads(parents)
    assert pkg.digest(b"mesh") in hashes
    monkeypatch.setattr(egress8, "permission", lambda db, code: "允许展示")
    req = SimpleNamespace(
        path_params={
            "pid": dbctx.pid,
            "v": 1,
            "rid": parent["rid"],
            "name": native.ARCHIVE,
        },
        url=SimpleNamespace(path="/api/studio/test/1/runs/x/handoff.zip"),
        headers={},
        method="GET",
        query_params={"audience": "external"},
    )
    with pytest.raises(ValueError, match="仅限内部"):
        egress8.outgoing(dbctx.store, req)
    req.query_params = {"audience": "internal"}
    egress8.outgoing(dbctx.store, req)
    monkeypatch.setattr(
        egress8,
        "permission",
        lambda db, code: "已撤回" if code == pkg.digest(b"mesh") else "允许展示",
    )
    with pytest.raises(ValueError, match="已撤回"):
        checked(dbctx.store, child, "audit.json")
    with pytest.raises(ValueError, match="已撤回"):
        submit(dbctx, v301.CHECK, raw)


def test_edit_uses_new_process_for_each_step(dbctx, original, monkeypatch):
    _, raw = original
    calls = []

    def worker(mode, source, **options):
        calls.append(mode)
        out = fixture_scene()
        if mode == "edit" or source == b"after":
            out["label"] = "FT-002"
            source = b"after"
        return source, out

    monkeypatch.setattr(native, "worker", worker)
    edited = submit(dbctx, v301.EDIT, raw)
    assert calls == ["inspect", "edit", "inspect"]
    changed = checked(dbctx.store, edited, native.ARCHIVE).read_bytes()
    assert changed != raw
    assert submit(dbctx, v301.CHECK, changed)["result"]["data"]["label"] == "FT-002"
    assert submit(dbctx, v301.CHECK, raw)["result"]["data"]["label"] == "FT-001"


@pytest.mark.parametrize(
    "key",
    [
        "label",
        "lamps",
        "materials",
        "fonts",
        "meshes",
        "cameras",
        "rail_sha256",
        "blender",
        "external",
        "packed_sha256",
    ],
)
def test_mutation_rejected(key):
    expected = fixture_scene()
    after = deepcopy(expected)
    after[key] = "drift"
    with pytest.raises(ValueError):
        native.compare(expected, after, "FT-001")


@pytest.mark.parametrize(
    "change", ["lens", "frame", "duplicate", "frame_count", "mesh", "external"]
)
def test_camera_and_recipe_checks(change, files):
    scene = fixture_scene()
    if change == "lens":
        scene["cameras"][2]["lens"] += 2
    elif change == "frame":
        scene["cameras"][3]["frame"] = 3
    elif change == "duplicate":
        scene["cameras"][6]["matrix"] = scene["cameras"][5]["matrix"]
    elif change == "frame_count":
        scene["frame_end"] = 9
    elif change == "external":
        scene["external"].append("missing.png")
    else:
        files["model.glb"] = b"wrong"
    with pytest.raises(ValueError):
        native.check_scene(scene, files)


def test_installed_worker_must_match_snapshot(files, tmp_path, monkeypatch):
    files[pkg.WORKER] = b"old"
    monkeypatch.setattr(
        native, "worker", lambda *a, **kw: pytest.fail("script version ignored")
    )
    with pytest.raises(ValueError, match="脚本版本"):
        native.reopen(files, tmp_path)


@pytest.mark.parametrize(
    "label", ["", "\n", "bad\tlabel", " abc", "字体", "Å", "a" * 65]
)
def test_label_requires_printable_or_supplied_font(label):
    with pytest.raises(ValueError):
        native.validate_label(label, {})


def test_default_label_and_invalid_media():
    native.validate_label("FT-100", {})
    with pytest.raises(ValueError):
        native.validate_label("FT-100", {"label.ttf": b"not a font"})
    with pytest.raises(ValueError):
        native.validate_surface(b"not a PNG")


def test_receiver_exit_codes(tmp_path, files, monkeypatch):
    monkeypatch.setattr(
        native, "worker", lambda *a, **kw: pytest.fail("file check invoked Blender")
    )
    raw, _, index = native.seal(files)
    working = tmp_path / "ok.zip"
    working.write_bytes(raw)
    missing = tmp_path / "missing.zip"
    payload = pkg.members(raw)
    del payload["source.blend"]
    missing.write_bytes(pkg.pack(payload))
    receipt = tmp_path / "receipt.json"
    receipt.write_bytes(
        pkg.encode(
            {
                "internal_only": True,
                "state": "review",
                "reopened": True,
                "manifest_sha256": pkg.digest(index),
            }
        )
    )
    dest = tmp_path / "result"

    def run(source, folder=dest):
        return main(
            ["audit", str(source), "--receipt", str(receipt), "--out", str(folder)]
        )

    assert run(working) == 0
    assert run(missing) == 1
    assert run(missing, tmp_path / "bad") == 2
    assert not (tmp_path / "bad" / native.ARCHIVE).exists()
    receipt.write_bytes(b"{}")
    assert run(working, tmp_path / "other") == 1
    assert not (tmp_path / "other").exists()
