"""Synthetic operator installs, rollbacks, migration and read-only director access."""

import json
import socket
import sqlite3
import sys
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.pipeline_registry import Registry, Stale
from frametrace.pipeline_registry.__main__ import main
from frametrace.pipeline_registry.guard import encoded
from frametrace.store import Store


def entry(**values):
    return {
        "id": "voice_a",
        "protocol": "http",
        "address": "http://127.0.0.1:18761/Voice",
        "steps": ["voice"],
        "model": "Local-A",
        "auth_ref": "broker.test",
        "zone": "machine",
        "label": "录音棚",
        "version": "2",
        **values,
    }


def test_check_digest_restore_and_history(tmp_path, monkeypatch):
    network = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr(socket, "socket", network)
    registry = Registry(tmp_path)
    batch = [entry(), entry(id="voice_b", protocol="rpc")]
    old = registry.catalog()
    check = registry.install(batch, revision=0, check_only=True)
    assert check["added"] == ["voice_a", "voice_b"]
    assert check["check_only"] and check["revision"] == 0
    with pytest.raises(Stale):
        registry.install(batch[:1], revision=0, expected_digest=check["digest"])
    assert registry.catalog() == old
    installed = registry.install(batch, revision=0, expected_digest=check["digest"])
    assert installed["revision"] == 1 and not installed["check_only"]
    assert installed["digest"] == check["digest"]
    registry.install([], revision=1, art_external=True)
    preview = registry.install([], revision=2, restore=0, check_only=True)
    assert preview["removed"] == check["added"] and not preview["art_external"]
    assert registry.catalog()["art_external"]
    registry.install([], revision=2, restore=0, expected_digest=preview["digest"])
    events = Registry(tmp_path).catalog()["changes"]
    assert [row["revision"] for row in events] == [3, 2, 1]
    assert events[0]["restored_from"] == 0 and events[0]["removed"] == check["added"]
    assert events[1]["art_external"]
    assert events[2]["added"] == check["added"]
    assert all(row["created"] and row["source"] == "admin" for row in events)
    assert "broker.test" not in str(events) and "127.0.0.1" not in str(events)
    network.assert_not_called()


def test_history_and_catalog_commit_together(tmp_path, monkeypatch):
    registry = Registry(tmp_path)
    initial = registry.catalog()
    monkeypatch.setattr(
        "frametrace.pipeline_registry.history.append",
        Mock(side_effect=sqlite3.OperationalError("full")),
    )
    with pytest.raises(sqlite3.OperationalError):
        registry.install([entry()], revision=0)
    assert Registry(tmp_path).catalog() == initial


@pytest.mark.parametrize(
    "patch",
    [
        {"address": "http://127.0.0.1:18762/Voice"},
        {"version": "3"},
        {"model": "Replacement"},
        {"auth_ref": "broker.another"},
        {"protocol": "job"},
    ],
)
def test_old_project_never_rebound_to_new_service(tmp_path, patch):
    registry = Registry(tmp_path)
    registry.install([entry()], revision=0)
    registry.save("p", {"revision": 0, "selections": {"voice": ["voice_a"]}})
    registry.install([], revision=1, restore=0)
    other = Registry(tmp_path)
    with pytest.raises(ValueError, match="ID"):
        other.install([entry(**patch)], revision=2)
    voice = next(s for s in other.view("p")["steps"] if s["id"] == "voice")
    assert voice["status"] == "blocked" and other.catalog()["revision"] == 2
    other.install([], revision=2, restore=1)
    assert (
        next(s for s in other.view("p")["steps"] if s["id"] == "voice")["status"]
        == "planned"
    )


def test_legacy_installation_backfill_once_and_bounded(tmp_path):
    old = tmp_path / "pipeline-registry.sqlite"
    snapshots = [
        encoded({"custom": [entry()], "art_external": False}),
        encoded({"custom": [], "art_external": False}),
    ]
    with sqlite3.connect(old) as db:
        db.execute(
            "CREATE TABLE registry_catalog(revision INTEGER PRIMARY KEY, config BLOB NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        db.executemany(
            "INSERT INTO registry_catalog(revision,config) VALUES(?,?)",
            enumerate(snapshots, 1),
        )
    for _ in range(2):
        registry = Registry(tmp_path)
        changes = registry.catalog()["changes"]
        assert len(changes) == 2 and changes[0]["source"] == "legacy"
        assert changes[1]["added"] == changes[0]["removed"] == ["voice_a"]
        with pytest.raises(ValueError, match="ID"):
            registry.install([entry(version="changed")], revision=2)
    for n in range(2, 24):
        registry.install([], revision=n, art_external=bool(n % 2))
    assert [row["revision"] for row in registry.catalog()["changes"]] == list(
        range(24, 4, -1)
    )
    with sqlite3.connect(old) as db:
        assert [
            row[0]
            for row in db.execute(
                "SELECT config FROM registry_catalog ORDER BY revision LIMIT 2"
            )
        ] == snapshots


def test_fingerprint_pins_target_not_only_revision(tmp_path):
    installations = [Registry(tmp_path / key) for key in ("one", "two")]
    for i, registry in enumerate(installations):
        registry.install([entry(address=f"http://127.0.0.1/{i}")], revision=0)
        registry.save("p", {"revision": 0, "selections": {"voice": ["voice_a"]}})
    fingerprint = installations[0].view("p")["fingerprint"]
    with pytest.raises(Stale):
        installations[1].probe(
            "p", "voice", "voice_a", fingerprint=fingerprint, approved=True
        )


def test_catalog_is_project_scoped_discovery_only(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    monkeypatch.setattr(Store, "submit", lambda *_a, **_kw: None)
    registry = Registry(tmp_path)
    registry.install([entry(), entry(id="voice_b", protocol="job")], revision=0)
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as c:
        pid = c.post("/api/new", data={"kind": "film", "text": "测试镜头。"}).json()[
            "pid"
        ]
        url = f"/api/director/{pid}/1"
        response = c.get(url + "/catalog")
        assert response.is_success and response.json() == registry.catalog()
        found = {row["id"]: row for row in response.json()["endpoints"]}
        assert found["ffprobe"]["probe"] == "binary" and not found["blender"]["probe"]
        assert (
            found["voice_a"]["probe"] == "http_head" and not found["voice_b"]["probe"]
        )
        assert found["voice_b"]["source"] == "admin"
        assert found["voice_a"]["label"] == found["voice_b"]["label"]
        settings = c.get(url + "/settings").json()
        stage = next(row for row in settings["steps"] if row["id"] == "voice")
        assert stage["choices"][-1]["media"] == ["audio/wav"]
        assert "broker.test" not in response.text and "127.0.0.1" not in response.text
        assert c.get(f"/api/director/{pid}/2/catalog").status_code >= 400
        assert c.post(url + "/catalog", json={"install": [entry()]}).status_code >= 400
        assert c.post(url + "/probe", json={"approved": True}).status_code >= 400
        assert registry.catalog()["revision"] == 1


def test_cli_preflight_and_explicit_probe(tmp_path, monkeypatch, capsys):
    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["registry", "--root", str(tmp_path), *args])
        main()
        return json.loads(capsys.readouterr().out)

    package = tmp_path / "endpoints.json"
    package.write_bytes(encoded([entry()]))
    install = ["--install", str(package), "--revision", "0"]
    receipt = invoke(*install, "--check")
    assert invoke()["revision"] == 0
    assert invoke(*install, "--expect-digest", receipt["digest"])["revision"] == 1
    registry = Registry(tmp_path)
    registry.save("p", {"revision": 0, "selections": {"qc": ["ffprobe"]}})
    args = [
        "--project",
        "p",
        "--probe",
        "qc",
        "ffprobe",
        "--fingerprint",
        invoke("--project", "p")["fingerprint"],
    ]
    calls = Mock(return_value={"kind": "binary", "reachable": True})
    monkeypatch.setattr("frametrace.pipeline_registry.adapters.probe_service", calls)
    for invalid in [
        args,
        args + ["--approve-probe", "--check"],
        ["--approve-probe"],
        ["--project", "p", "--probe", "qc", "ffprobe", "--approve-probe"],
    ]:
        with pytest.raises(SystemExit):
            invoke(*invalid)
    calls.assert_not_called()
    assert invoke(*args, "--approve-probe")["reachable"]
    assert calls.call_count == 1


def test_unicode_health_url_is_quoted_without_mounting_secrets(tmp_path, monkeypatch):
    registry = Registry(tmp_path)
    registry.install([entry(address="http://127.0.0.1/测")], revision=0)
    state = registry.save("p", {"revision": 0, "selections": {"voice": ["voice_a"]}})
    transport = Mock()
    transport.request.side_effect = OSError("offline")
    monkeypatch.setattr(
        "frametrace.pipeline_registry.adapters.HTTPConnection",
        lambda *a, **kw: transport,
    )
    result = registry.probe(
        "p", "voice", "voice_a", fingerprint=state["fingerprint"], approved=True
    )
    assert not result["reachable"] and not result["billable_order"]
    transport.request.assert_called_once_with(
        "HEAD", "/%E6%B5%8B", headers={"Connection": "close"}
    )
    transport.close.assert_called_once_with()
