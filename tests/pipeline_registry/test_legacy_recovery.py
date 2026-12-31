"""Synthetic catalogues produced by builds before immutable service IDs."""

import sqlite3
from contextlib import closing
from unittest.mock import Mock

import pytest

from frametrace.pipeline_registry import Registry, Stale
from frametrace.pipeline_registry.guard import encoded


def _record(ident="voice_a", version="1"):
    return {
        "id": ident,
        "protocol": "http",
        "label": "录音棚",
        "address": f"http://127.0.0.1:18761/Voice/{version}",
        "auth_ref": "broker.local",
        "zone": "machine",
        "version": version,
        "steps": ["voice"],
        "model": "LocalVoice",
    }


def _legacy_write(registry, revision, *entries):
    data = encoded({"custom": list(entries), "art_external": False})
    with closing(sqlite3.connect(registry.db)) as db, db:
        db.execute(
            "INSERT INTO registry_catalog(revision, config) VALUES(?, ?)",
            (revision, data),
        )
    return data


def _voice(view):
    return next(s for s in view["steps"] if s["id"] == "voice")


def _project(registry):
    registry.install([_record(), _record("voice_b")], revision=0)
    registry.save("old", {"revision": 0, "selections": {"voice": ["voice_a"]}})


def test_old_project_cannot_use_latest_incarnation_of_ambiguous_id(
    tmp_path, monkeypatch
):
    reg = Registry(tmp_path)
    _project(reg)
    # A legacy client removes the endpoint and later installs another version
    # under the same ID without writing the modern change/binding tables.
    _legacy_write(reg, 2, _record("voice_b"))
    old = _legacy_write(reg, 3, _record("voice_b"), _record(version="2"))
    reg = Registry(tmp_path)
    view = reg.view("old")
    current = _voice(view)
    assert current["status"] == "blocked"
    assert current["selected"] == ["voice_a"] and "历史" in current["reason"]
    assert not current["transfers"] and not current["outbound"]
    assert not view["sent"]
    catalog = reg.catalog()
    endpoints = {x["id"]: x for x in catalog["endpoints"]}
    assert endpoints["voice_a"]["binding_conflict"]
    assert not endpoints["voice_a"]["enabled"] and endpoints["voice_a"]["probe"] is None
    assert (
        endpoints["voice_b"]["enabled"] and endpoints["voice_b"]["probe"] == "http_head"
    )
    assert "127.0.0.1" not in str(catalog) and "broker.local" not in str(view)

    probe = Mock(side_effect=AssertionError("unexpected probe"))
    broker = Mock()
    monkeypatch.setattr("frametrace.pipeline_registry.adapters.probe_service", probe)
    op = ("old", "voice", "voice_a")
    options = {"fingerprint": view["fingerprint"], "approved": True}
    with pytest.raises(ValueError, match="已受限"):
        reg.probe(*op, **options)
    with pytest.raises(ValueError, match="已受限"):
        reg.mount(*op, broker=broker, **options)
    probe.assert_not_called()
    broker.mount.assert_not_called()
    assert (
        _voice(reg.preview("other", {"selections": {"voice": ["voice_a"]}}))["status"]
        == "blocked"
    )
    with pytest.raises(ValueError, match="历史"):
        reg.save("other", {"revision": 0, "selections": {"voice": ["voice_a"]}})

    # A clean replacement remains installable without embedding presentation-
    # only quarantine metadata in the persisted endpoint records.
    reg.install([_record("voice_c", "2")], revision=3)
    reopened = Registry(tmp_path)
    assert _voice(reopened.view("old"))["status"] == "blocked"
    repaired = reopened.save(
        "old", {"revision": 1, "selections": {"voice": ["voice_c"]}}
    )
    assert _voice(repaired)["status"] == "planned"
    assert _voice(repaired)["selected"] == ["voice_c"]
    with closing(sqlite3.connect(reg.db)) as db:
        assert (
            db.execute(
                "SELECT config FROM registry_catalog WHERE revision=3"
            ).fetchone()[0]
            == old
        )
        assert (
            b"binding_conflict"
            not in db.execute(
                "SELECT config FROM registry_catalog WHERE revision=4"
            ).fetchone()[0]
        )
    reopened.install([], revision=4, restore=0)
    with pytest.raises(ValueError, match="旧执行端 ID"):
        reopened.install([], revision=5, restore=1)


def test_legacy_same_binding_rollback_does_not_quarantine(tmp_path):
    reg = Registry(tmp_path)
    _project(reg)
    _legacy_write(reg, 2, _record("voice_b"))
    _legacy_write(reg, 3, _record("voice_b"), _record())
    reopened = Registry(tmp_path)
    assert _voice(reopened.view("old"))["status"] == "planned"
    assert _voice(reopened.view("old"))["transfers"][0]["connection"] == "voice_a"


def test_open_handle_does_not_skip_legacy_revisions(tmp_path):
    reg = Registry(tmp_path)
    _project(reg)
    assert _voice(reg.view("old"))["status"] == "planned"
    _legacy_write(reg, 2, _record(version="2"))
    with closing(sqlite3.connect(reg.db)) as db, db:
        db.execute(
            "INSERT INTO registry_catalog(revision, config) SELECT 3, config FROM registry_catalog WHERE revision=1"
        )
    # Final bytes can match the old binding, despite a conflicting revision
    # in between. Installing over the gap would prevent subsequent backfill.
    with pytest.raises(Stale, match="重新打开"):
        reg.view("old")
    for check in (True, False):
        with pytest.raises(Stale, match="重新打开"):
            reg.install([_record("another")], revision=3, check_only=check)
    fresh = Registry(tmp_path)
    assert [e["revision"] for e in fresh.catalog()["changes"]] == [3, 2, 1]
    assert _voice(reg.view("old"))["status"] == "blocked"


def test_initial_backfill_and_cross_batch_quarantine(tmp_path):
    # Load a pre-journal database. The conflicting endpoint sorts into a
    # second SQL bind batch. A similar name on the first page remains usable.
    path = tmp_path / "pipeline-registry.sqlite"
    clean = [_record(f"studio_{n}") for n in range(500)]
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE registry_catalog(revision INTEGER PRIMARY KEY, config BLOB NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)"
        )
        db.executemany(
            "INSERT INTO registry_catalog(revision, config) VALUES(?, ?)",
            [
                (
                    n,
                    encoded(
                        {
                            "custom": clean + [_record(version=str(n))],
                            "art_external": False,
                        }
                    ),
                )
                for n in (1, 2)
            ],
        )
    reg = Registry(tmp_path)
    listing = reg.catalog()
    assert len(listing["endpoints"]) == 511
    assert listing["changes"][0]["changed"] == ["voice_a"]
    assert [e["id"] for e in listing["endpoints"] if e.get("binding_conflict")] == [
        "voice_a"
    ]
    assert (
        _voice(reg.preview("local", {"selections": {"voice": ["studio_499"]}}))[
            "status"
        ]
        == "planned"
    )
    refused = reg.retry("local", "voice", task={"selections": {"voice": ["voice_a"]}})
    assert refused["status"] == "blocked" and not refused["transfers"]
