"""Check the integrity of existing local lab records across edits, revocations and backups."""

import base64
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from frametrace import vault
from frametrace.app import create_app
from frametrace.production_lab import core


@pytest.fixture(autouse=True)
def manual_builds(monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")


def workspace(directory):
    return TestClient(create_app(directory), headers={"x-frametrace": "local"})


def project(api):
    item = api.get("/api/projects").raise_for_status().json()[0]
    assert item["v"] == 1
    return item["pid"]


def request_for(step, parent=None, **edits):
    return {
        "step": step,
        "inputs": {**core.feature(step).example, **edits},
        "catalog": core.revision(),
        "parent": parent,
        "client_id": uuid4().hex,
    }


def save(api, base, body):
    return api.post(base + "/run", json=body).raise_for_status().json()


def recall(api, base, record):
    step = record["result"]["step"]
    history = (
        api.get(base + "/history", params={"step": step}).raise_for_status().json()
    )
    assert record["job"] in {row["job"] for row in history["items"]}
    url = base + "/runs/" + record["job"]
    assert api.get(url).raise_for_status().json() == record
    assert record["result"]["files"]
    for entry in record["result"]["files"]:
        data = api.get(url + "/file/" + entry["name"]).raise_for_status().content
        assert len(data) == entry["size"]
        assert core.sha(data) == entry["sha256"]


def revoke(directory, digest):
    with closing(sqlite3.connect(directory / "workspace.sqlite")) as db, db:
        db.execute("insert into rights_log(sha,scope) values(?, '撤回')", (digest,))


def check_blocked(api, base, record, body):
    url = base + "/runs/" + record["job"]
    assert api.get(url).status_code == 409
    assert (
        api.get(url + "/file/" + record["result"]["files"][0]["name"]).status_code
        == 409
    )
    assert api.post(base + "/run", json=body).status_code == 409


def test_revoke_original_input_blocks_grandchild_and_further_edits(tmp_path):
    with workspace(tmp_path) as api:
        base = f"/api/lab/{project(api)}/1"
        source = save(api, base, request_for(192))
        child = save(api, base, request_for(192, source["job"], db=-7))
        request = request_for(192, child["job"], db=-5)
        last = save(api, base, request)
        assert len({r["result"]["input_sha256"] for r in (source, child, last)}) == 3
        recall(api, base, last)
        revoke(tmp_path, source["result"]["input_sha256"])
        check_blocked(api, base, last, request)
        edit = request_for(192, last["job"], db=-3)
        assert api.post(base + "/run", json=edit).status_code == 409
        # Revocation only affects this chain, not the whole workspace.
        recall(api, base, save(api, base, request_for(201)))


@pytest.mark.parametrize(
    "step,field",
    [
        (192, "wav"),
        (193, "wav_a"),
        (193, "wav_b"),
        (221, "reference"),
        (224, "codex"),
        (224, "seedream"),
        (224, "minimax"),
    ],
)
def test_revoke_embedded_original_before_reopen_or_new_run(tmp_path, step, field):
    body = request_for(step)
    args = body["inputs"]
    if field == "reference":
        content = core.feature(224).example["channels"]["codex"]["image"]
        args["scene"]["reference"] = content
    elif step == 224:
        content = args["channels"][field]["image"]
    else:
        content = args[field]
    raw = base64.b64decode(content.split(",")[-1], validate=True)
    digest = core.sha(raw)
    with workspace(tmp_path) as api:
        base = f"/api/lab/{project(api)}/1"
        record = save(api, base, body)
        assert digest != record["result"]["input_sha256"]
        assert all(digest != entry["sha256"] for entry in record["result"]["files"])
        revoke(tmp_path, digest)
        check_blocked(api, base, record, body)
        fresh = {**body, "client_id": uuid4().hex}
        assert api.post(base + "/run", json=fresh).status_code == 409


@pytest.mark.parametrize("damage", ["missing", "changed"])
def test_broken_blob_stops_replay_and_vault_backup(tmp_path, damage):
    root = tmp_path / "workspace"
    with workspace(root) as api:
        base = f"/api/lab/{project(api)}/1"
        body = request_for(210)
        record = save(api, base, body)
        assert len(record["result"]["files"]) > 1
        # Break just one file, then request a different, undamaged sibling.
        name = record["result"]["files"][-1]["name"]
        with closing(sqlite3.connect(root / "workspace.sqlite")) as db, db:
            action = (
                "delete from lab_files"
                if damage == "missing"
                else "update lab_files set body=zeroblob(length(body))"
            )
            changed = db.execute(
                action + " where job=? and name=?", (record["job"], name)
            )
            assert changed.rowcount == 1
        check_blocked(api, base, record, body)
    archive = tmp_path / "incomplete.zip"
    with pytest.raises(ValueError):
        vault.backup(root, archive)
    assert not archive.exists()


def test_old_revision_allows_history_and_reopen_but_no_writes(tmp_path):
    with workspace(tmp_path) as api:
        pid = project(api)
        base = f"/api/lab/{pid}/1"
        request = request_for(210)
        saved = save(api, base, request)
        data = api.get(f"/api/p/{pid}").raise_for_status().json()["data"]
        data["title"] += " R2"
        updated = api.put(f"/api/p/{pid}/1", json=data).raise_for_status().json()
        assert updated["v"] == 2
        recall(api, base, saved)
        assert api.post(base + "/run", json=request).status_code == 409
        assert api.post(base + "/run", json=request_for(210)).status_code == 409
        current = f"/api/lab/{pid}/2"
        assert (
            not api.get(current + "/history?step=210")
            .raise_for_status()
            .json()["items"]
        )
        assert api.get(current + "/runs/" + saved["job"]).status_code == 404
        recall(api, current, save(api, current, request_for(210)))


def test_vault_restore_reopens_parent_and_child_without_recomputation(tmp_path):
    root = tmp_path / "source"
    with workspace(root) as api:
        base = f"/api/lab/{project(api)}/1"
        parent = save(api, base, request_for(192))
        request = request_for(192, parent["job"], db=-4)
        child = save(api, base, request)
    archive = tmp_path / "complete.zip"
    restored = tmp_path / "restored"
    manifest = vault.backup(root, archive)
    assert vault.verify(archive) == manifest
    assert vault.restore(archive, restored) == manifest
    with workspace(restored) as api:
        recall(api, base, parent)
        recall(api, base, child)
        assert save(api, base, request) == child
        revoke(restored, parent["result"]["input_sha256"])
        check_blocked(api, base, child, request)
    with workspace(root) as api:
        recall(api, base, child)
