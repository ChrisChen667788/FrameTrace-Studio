"""01. Independent install, rejection and revision recovery exercises."""

import socket

import pytest

from frametrace.pipeline_registry import Registry, Stale


def booth(protocol):
    return {
        "id": "booth_" + protocol,
        "protocol": protocol,
        "label": "同名录音棚",
        "address": "http://127.0.0.1:18761/" + protocol,
        "steps": ["voice"],
        "model": "studio",
        "version": "2",
        "zone": "machine",
        "auth_ref": "broker.local",
    }


def test_discovery_on_clean_reopen_preserves_protocol_media_and_origin(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(socket, "socket", lambda *a, **kw: pytest.fail("network"))
    Registry(tmp_path).install([booth("rpc"), booth("http")], revision=0)
    view = Registry(tmp_path).catalog()
    assert not view["sent"]
    rows = [r for r in view["endpoints"] if r["label"] == "同名录音棚"]
    assert {(r["id"], r["protocol"]) for r in rows} == {
        ("booth_rpc", "rpc"),
        ("booth_http", "http"),
    }
    for r in rows:
        assert r["media"] == ["audio/wav"] and r["source"] == "admin"
        assert not {"address", "auth_ref"}.intersection(r)


def test_duplicate_id_mid_install_leaves_no_partial_history(tmp_path):
    registry = Registry(tmp_path)
    initial = registry.catalog()
    with pytest.raises(ValueError, match="ID"):
        registry.install([booth("rpc"), booth("http"), booth("rpc")], revision=0)
    assert Registry(tmp_path).catalog() == initial


def test_restore_nonempty_catalog_does_not_revive_external_permission(tmp_path):
    registry = Registry(tmp_path)
    registry.install([booth("http")], revision=0, art_external=True)
    first = registry.catalog()
    registry.install([booth("rpc")], revision=1)
    preview = registry.install([], revision=2, restore=1, check_only=True)
    assert preview["removed"] == ["booth_rpc"] and not preview["art_external"]
    Registry(tmp_path).install([], revision=2, art_external=False)
    with pytest.raises(Stale):
        registry.install([], revision=2, restore=1, expected_digest=preview["digest"])
    assert registry.catalog()["revision"] == 3
    registry.install([], revision=3, restore=1)
    final = Registry(tmp_path).catalog()
    assert final["revision"] == 4 and not final["art_external"]
    assert final["endpoints"] == first["endpoints"]
    assert final["changes"][0]["restored_from"] == 1
