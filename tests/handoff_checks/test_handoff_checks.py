"""Offline transfer, revocation, dependency and interrupted cut-over checks."""

import errno
import hashlib
import json
import platform
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest

from frametrace import (
    blend_bundle,
    blend_lock,
    continuity,
    handoff,
    layers8,
    vault,
)
from frametrace import handoff_media as media
from frametrace.projects import extract
from frametrace.store import Store
from frametrace.studio_ops.v102 import prepare
from frametrace.version import VERSION


@pytest.fixture(scope="module")
def film(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("handoff"), build_samples=False)
    p = extract("review", ["甲。乙。"])
    p.voice = False
    pid = store.create(p)
    task = store.submit(pid, 1)
    if task:
        task.result(timeout=120)
    assert store.view(pid)["status"] == "ready"
    yield store, pid
    store.close()


def _ledger(db, pid, h, mode="撤回", until=""):
    prepare(db)
    db.execute(
        "insert into rights_log(sha,scope,until,proof,pid) values(?,?,?,?,?)",
        (h, mode, until, "fixture", pid),
    )


def test_017_derivatives(film):
    store, pid = film
    with store.tx() as db:
        d = handoff.Dossier(store, db, pid, 1)
        raw, key = d.course()
        assert (raw, key) == d.course()
        assert (
            handoff.download(raw, "course.zip", "application/zip").headers[
                "Cache-Control"
            ]
            == "private, no-store"
        )
        for h in (
            handoff.sha(raw),
            key,
            handoff.sha((d.root / "captions.srt").read_bytes()),
        ):
            _ledger(db, pid, h)
            with pytest.raises(ValueError, match="course.zip"):
                d.course()
            _ledger(db, pid, h, "仅内部", "2099-01-01")
            assert d.course()[1] == key
        with pytest.raises(ValueError, match="内部"):
            d.course("external")


def test_018_expiry(film):
    store, pid = film
    with store.tx() as db:
        d = handoff.Dossier(store, db, pid, 1)
        parent = handoff.sha(b"source")
        intermediate = handoff.sha(b"material")
        db.execute(
            "create table if not exists art_sources(pid text, asset text, source text, batch text, primary key(pid,asset,source,batch))"
        )
        for a, b in [
            (d.artifact, intermediate),
            (intermediate, parent),
            (parent, intermediate),
        ]:
            db.execute("insert into art_sources values(?,?,?,?)", (pid, a, b, "check"))
        _ledger(db, pid, parent, "仅内部", "2000-01-01")
        with pytest.raises(ValueError, match="已过期"):
            d.image()
        with pytest.raises(ValueError, match="已过期"):
            d.course()
        _ledger(db, pid, parent, "仅内部", "2099-01-01")
        assert d.image()


def test_019_explain(film):
    store, pid = film
    with store.tx() as db:
        d = handoff.Dossier(store, db, pid, 1)
        with pytest.raises(ValueError, match="preview.png.*外部.*更换素材"):
            d.image("external")


def test_020_matching(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    new = tmp_path / "new"
    new.mkdir()
    (old / "label.png").write_bytes(b"original")
    (new / "label.png").write_bytes(b"wrong")
    ref = media.scan(old, "old")
    assert (
        media.preview(ref, media.scan(new, "source"))["matches"][0]["state"]
        == "同名异件"
    )
    (new / "renamed.png").write_bytes(b"original")
    plan = media.preview(ref, media.scan(new, "source"))
    assert plan["matches"][0]["target"] == "renamed.png"
    out = tmp_path / "result"
    media.transfer(ref, new, out, plan["digest"])
    assert (out / "label.png").read_bytes() == b"original"
    new.rename(tmp_path / "removed")
    assert media.scan(new, "source")["issues"][0]["state"] == "介质失联"


def test_033_scan(tmp_path, monkeypatch):
    root = tmp_path / "media"
    root.mkdir()
    inner = root / "sub"
    inner.mkdir()
    (root / "clip.wav").write_bytes(b"sound")
    source = media.scan(root, "origin")
    (root / "second.wav").write_bytes(b"sound")
    (root / "clip.wav").rename(root / "moved.wav")
    assert not media.preview(source, media.scan(root, "source"))["ready"]
    original = Path.iterdir

    def denied(p):
        if p == inner:
            raise PermissionError(errno.EACCES, "denied")
        return original(p)

    monkeypatch.setattr(Path, "iterdir", denied)
    rows = media.scan(root, "source")
    assert rows["issues"][0]["state"] == "不可读" and not rows["ready"]


def test_034_placeholder(tmp_path):
    for attr in (0x1000, 0x40000, 0x400000):
        assert media.placeholder(SimpleNamespace(st_file_attributes=attr), "pic.png")
    assert media.placeholder(SimpleNamespace(st_flags=0x40000000), "pic.png")
    (tmp_path / "image.png.icloud").write_bytes(b"stub")
    (tmp_path / "empty.png").touch()
    rows = media.scan(tmp_path, "new")["rows"]
    assert {r["state"] for r in rows} == {"云占位", "空文件"}
    assert all("sha256" not in r for r in rows)


def test_040_disk(tmp_path, monkeypatch):
    root = tmp_path / "media"
    root.mkdir()
    (root / "pic.png").write_bytes(b"pixels")
    ref = media.scan(root, "origin")
    plan = media.preview(ref, media.scan(root, "source"))
    target = tmp_path / "fresh"

    def full(src, out, n):
        out.write(b"partial")
        raise OSError(errno.ENOSPC, "no space")

    with monkeypatch.context() as m:
        m.setattr(shutil, "copyfileobj", full)
        with pytest.raises(OSError):
            media.transfer(ref, root, target, plan["digest"])
    assert list(tmp_path.iterdir()) == [root]
    assert media.transfer(ref, root, target, plan["digest"])["bytes"] == 6
    assert (target / "pic.png").read_bytes() == b"pixels"


def test_088_revoke(film, tmp_path):
    store, pid = film
    with store.tx() as db:
        d = handoff.Dossier(store, db, pid, 1)
        data = d.image()
        copy = tmp_path / "independent.png"
        copy.write_bytes(data)
        assert handoff.sha(copy.read_bytes()) == handoff.sha(data)
        source = handoff.sha((d.root / "poster.jpg").read_bytes())
        _ledger(db, pid, source)
        with pytest.raises(ValueError, match="已撤回"):
            d.image()
        assert copy.read_bytes() == data
        _ledger(db, pid, source, "仅内部", "2099-01-01")


def _package():
    scene = {
        "embedded": [],
        "weak": [],
        "fonts": ["Demo"],
        "blender": "fixture",
        "external": [],
    }
    files = {k: k.encode() for k in blend_bundle.LINKS}
    files[blend_bundle.WORKER] = (
        Path(blend_lock.__file__).with_name("blend_worker.py").read_bytes()
    )
    versions = {
        "blender": "fixture",
        "frametrace": VERSION,
        "python": platform.python_version(),
        "worker_sha256": blend_bundle.digest(files[blend_bundle.WORKER]),
    }
    files["scene.json"] = json.dumps(scene).encode()
    files["versions.json"] = json.dumps(versions).encode()
    files["label.ttf"] = b"fixture"
    index = blend_bundle.manifest(files, scene)
    raw = blend_bundle.pack(dict(files, **{blend_bundle.INDEX: index}))
    return raw, {
        "blender": "fixture",
        "archive_sha256": blend_bundle.digest(raw),
        "manifest_sha256": blend_bundle.digest(index),
    }


def test_141_rebuild():
    raw, receipt = _package()
    r = blend_lock.inventory(raw, receipt, Path(__file__))
    assert r["fonts"]["label.ttf"] == hashlib.sha256(b"fixture").hexdigest()
    assert not r["version_mismatch"] and len(r["members"]) == 8
    with pytest.raises(ValueError):
        blend_lock.inventory(raw + b"wrong", receipt, __file__)


def test_144_runtime(tmp_path):
    raw, receipt = _package()
    file = tmp_path / "copy"
    file.write_bytes(Path(__file__).read_bytes())
    lock = blend_lock.inventory(raw, receipt, __file__)
    q = blend_lock.compare(lock, blend_lock.inventory(raw, receipt, file))
    assert (
        q["candidate"] and not q["rebuild_verified"] and not q["independent_acceptance"]
    )
    file.write_bytes(b"different")
    assert blend_lock.compare(lock, blend_lock.inventory(raw, receipt, file))[
        "changed"
    ] == ["runtime"]


def test_185_rollback(tmp_path, monkeypatch):
    source = tmp_path / "src"
    copy = tmp_path / "new"
    archive = tmp_path / "backup.zip"
    pointer = tmp_path / "active"
    store = Store(source, build_samples=False)
    with store.tx() as db:
        pid, body = db.execute("select pid,body from revision limit 1").fetchone()
        db.executemany(
            "insert into revision(pid,v,body,reason) values(?,?,?,?)",
            [(pid, i, body, "fixture") for i in range(2, 202)],
        )
    store.close()
    vault.backup(source, archive)
    layers8.migrate(archive, copy)
    assert continuity.verify(copy)["revisions"] == 203
    continuity.switch(pointer, 0, source)
    before = pointer.read_bytes()
    files = set(tmp_path.iterdir())

    def interrupted(*_):
        raise OSError(errno.ENOSPC, "disk full")

    with monkeypatch.context() as m:
        m.setattr(continuity.os, "fsync", interrupted)
        with pytest.raises(OSError):
            continuity.switch(pointer, 1, copy)
    assert pointer.read_bytes() == before and set(tmp_path.iterdir()) == files
    continuity.switch(pointer, 1, copy)
    assert continuity.switch(pointer, 2)["active"]["root"] == str(source.resolve())
    manifest = copy / "migration8.json"
    original = manifest.read_bytes()
    payload = json.loads(original)
    payload["revisions"].append(payload["revisions"][0])
    manifest.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="重复"):
        continuity.switch(pointer, 3)
    manifest.write_bytes(original)
    assert continuity.switch(pointer, 3)["active"]["root"] == str(copy.resolve())
