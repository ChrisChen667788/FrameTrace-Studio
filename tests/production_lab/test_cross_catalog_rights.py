"""Test revocations using local PCM and the three production catalogues together."""

import base64
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from frametrace import production_plus as plus
from frametrace import production_workshop as workshop
from frametrace.app import create_app
from frametrace.production_lab import core
from frametrace.production_plus import gateway


@pytest.fixture
def desk(monkeypatch, tmp_path):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as api:
        p = api.get("/api/projects").raise_for_status().json()[0]
        yield api, f"/{p['pid']}/{p['v']}", tmp_path / "workspace.sqlite"


def request(step, **fields):
    catalogue = core if step < 251 else plus if step < 401 else workshop
    return {
        "step": step,
        "client_id": uuid4().hex,
        "catalog": catalogue.revision(),
        "parent": None,
        "inputs": catalogue.feature(step).example | fields,
    }


def revoke(db_path, source):
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("insert into rights_log(sha,scope) values(?, '撤回')", (source,))


def url(prefix, record):
    return (
        prefix
        + "/cases/"
        + record["job"]
        + "?result_sha256="
        + record["result"]["result_sha256"]
    )


def test_lab_rejects_public_run_before_persisting(desk):
    api, project, _ = desk
    root = "/api/lab" + project
    assert api.post(root + "/run?audience=public", json=request(192)).status_code == 403
    assert not api.get(root + "/history?step=192").json()["items"]


@pytest.mark.parametrize("legacy", [True, False])
def test_revoked_pcm_cannot_be_reexported_as_a_different_tools_input(desk, legacy):
    api, project, db_path = desk
    lab = "/api/lab" + project
    origin = request(192)
    clip = api.post(lab + "/run", json=origin).raise_for_status().json()
    data = (
        api.get(lab + "/runs/" + clip["job"] + "/file/ducked.wav")
        .raise_for_status()
        .content
    )
    encoded = base64.b64encode(data).decode()
    assert encoded != origin["inputs"]["wav"]
    root = "/api/plus" + project
    second = (
        api.post(root + "/run", json=request(341, wav=encoded))
        .raise_for_status()
        .json()
    )
    link = url(root, second)
    assert api.get(link).status_code == 200
    if legacy:
        # The first production lab stored a report and PCM but no source edges.
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("delete from art_sources where batch=?", (clip["job"],))
    revoke(db_path, core.sha(base64.b64decode(origin["inputs"]["wav"])))
    assert api.get(link).status_code == 409
    assert (
        api.post(
            "/api/workshop" + project + "/run", json=request(491, wav=encoded)
        ).status_code
        == 409
    )
    assert api.post(lab + "/run", json=request(201)).status_code == 200


@pytest.mark.parametrize("legacy", [True, False])
def test_handoff_rechecks_the_actual_received_bytes(desk, legacy):
    api, project, db_path = desk
    root = "/api/workshop" + project
    req = request(547)
    record = api.post(root + "/run", json=req).raise_for_status().json()
    raw = base64.b64decode(req["inputs"]["received"][0]["base64"])
    assert core.sha(raw) != req["inputs"]["index"][0]["sha256"]
    if legacy:
        # Earlier records have no stored incoming-byte link.
        with closing(sqlite3.connect(db_path)) as db, db:
            db.execute("delete from art_sources where batch=?", (record["job"],))
    assert api.get(url(root, record)).status_code == 200
    revoke(db_path, core.sha(raw))
    assert api.get(url(root, record)).status_code == 409
    assert api.post(root + "/run", json=request(547)).status_code == 409


def test_plus_checks_revocation_during_archive_compression(desk, monkeypatch):
    api, project, db_path = desk
    root = "/api/plus" + project
    body = request(347)
    record = api.post(root + "/run", json=body).raise_for_status().json()
    original = gateway.bundle

    def block_after_compression(*args):
        bundle = original(*args)
        revoke(db_path, core.sha(base64.b64decode(body["inputs"]["png"])))
        return bundle

    monkeypatch.setattr(gateway, "bundle", block_after_compression)
    assert api.get(url(root, record)).status_code == 409


def test_plus_refuses_incompatible_workshop_case(desk):
    api, project, _ = desk
    root = "/api/workshop" + project
    record = api.post(root + "/run", json=request(547)).raise_for_status().json()
    assert api.get(url("/api/plus" + project, record)).status_code == 422
    assert api.get(url(root, record)).status_code == 200
