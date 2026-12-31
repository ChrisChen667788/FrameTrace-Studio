"""Frame review can only jump inside the selected, byte-identical build."""

import json
import os
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.egress8 import _matches_review
from frametrace.studio_ops import v102

MASTER = b"approved"
SHOT = b"one shot"
SWAP = b"replaced"


def digest(body):
    return sha256(body).hexdigest()


@pytest.fixture
def desk(dbctx):
    c = dbctx
    (c.root / "shots").mkdir()
    (c.root / "movie.mp4").write_bytes(MASTER)
    (c.root / "shots/S01.mp4").write_bytes(SHOT)
    c.report = {
        "sha256": digest(MASTER),
        "frames": 72,
        "fps": 24,
        "shots": [{"id": "S01", "sha256": digest(SHOT)}],
    }
    with c.store.tx() as db:
        db.execute(
            "insert into build(pid,v,status,report) values(?,1,'ready',?)",
            (c.pid, json.dumps(c.report)),
        )
    with TestClient(
        create_app(c.store.root), headers={"x-frametrace": "local"}
    ) as c.http:
        yield c


@pytest.mark.parametrize("name,content", [("movie.mp4", MASTER), ("S01.mp4", SHOT)])
def test_same_path_and_length_replacement(desk, name, content):
    c = desk
    url = f"/api/files/{c.pid}/1/{name}"
    path = c.root / ("shots" if name.startswith("S") else "") / name
    receipt = {"x-ft-review": digest(content)}
    assert c.http.get(url, headers=receipt).content == content
    assert c.http.get(url, headers={**receipt, "Range": "bytes=0-3"}).status_code == 206
    before = path.stat()
    assert before.st_size == len(SWAP)
    changed = path.with_suffix(".new")
    changed.write_bytes(SWAP)
    os.utime(changed, ns=(before.st_atime_ns, before.st_mtime_ns))
    changed.replace(path)
    for value in [digest(content), digest(SWAP), "", digest(SWAP).upper()]:
        for extra in [{}, {"Range": "bytes=0-3"}]:
            assert (
                c.http.get(url, headers={"x-ft-review": value, **extra}).status_code
                == 403
            )
    path.write_bytes(content)
    assert c.http.get(url, headers=receipt).content == content
    v102.run(c, {"hash": digest(content), "action": "撤回", "proof": "review"})
    assert c.http.get(url, headers=receipt).status_code == 403


def test_no_fallback_to_untrusted_shot_or_missing_receipt(desk):
    c = desk
    shot = c.report["shots"][0]
    for report in ["not-json", "{}", json.dumps({"shots": [shot, shot]})]:
        with c.store.tx() as db:
            db.execute("update build set report=? where pid=?", (report, c.pid))
        r = c.http.get(
            f"/api/files/{c.pid}/1/S01.mp4", headers={"x-ft-review": digest(SHOT)}
        )
        assert r.status_code == 403


def test_program_must_be_unique_in_checked_x401_manifest():
    file = {"name": "program.mp4", "sha256": digest(MASTER)}

    def matches(op, files):
        return _matches_review(
            None,
            None,
            None,
            "program.mp4",
            digest(MASTER),
            None,
            {"op": op, "files": files},
        )

    assert matches("x401", [file])
    assert not matches("x402", [file])
    assert not matches("x401", [file, file])
    assert not matches("x401", [{**file, "sha256": digest(SWAP)}])


def test_marker_identity_and_exact_clock(desk):
    c = desk
    url = f"/api/review/{c.pid}/1/95"
    data = {
        "session": "QC1",
        "fps_num": 24000,
        "fps_den": 1000,
        "steps": [{"id": "A", "source": "source", "start": 0, "end": 72}],
        "annotations": [{"id": "Q", "step": "A", "frame": 10, "note": "check"}],
    }
    binding = {"sha256": digest(MASTER), "frames": 72}
    page = {**data, "media_binding": binding}
    assert c.http.post(url, json=data).status_code == 200
    assert c.http.post(url, json=page).json()["result"]["media_binding"] == binding
    for patch in [
        {"fps_den": 1001},
        {"media_binding": None},
        {"media_binding": {**binding, "frames": 73}},
        {"media_binding": {**binding, "frames": 71}},
        {"media_binding": {**binding, "sha256": digest(SWAP)}},
        {"media_binding": {**binding, "path": "movie.mp4"}},
        {"steps": [{"id": "A", "source": "source", "start": 0, "end": 73}]},
    ]:
        assert c.http.post(url, json={**page, **patch}).status_code == 422
    with c.store.tx() as db:
        db.execute("update build set report='broken' where pid=?", (c.pid,))
    assert c.http.post(url, json=page).status_code == 422
