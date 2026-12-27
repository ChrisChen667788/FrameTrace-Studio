"""Runs on the actual snapshot, with only the operations included in that tag."""

import re
from pathlib import Path
from fastapi.testclient import TestClient
from frametrace.app import create_app
from frametrace.version import VERSION
from frametrace.vault import backup, restore
import pytest


def test_catalog_and_local_transaction(dbctx, tmp_path):
    root = dbctx.store.root
    with TestClient(create_app(root), headers={"x-frametrace": "local"}) as c:
        catalog = c.get("/api/studio/catalog").json()
        tools = catalog["tools"]
        assert (
            tools[-1]["version"] == VERSION
            and catalog["version"]
            == VERSION
            == c.get("/api/identity").json()["version"]
        )
        assert len(tools) == len({t["id"] for t in tools})
        for t in tools:
            assert t["kind"] in ("cad", "film", "all")
            assert isinstance(t["title"], str) and t["hint"]
            assert len(t["fields"]) == len(set(f["key"] for f in t["fields"]))
            for f in t["fields"]:
                assert f["type"] in (
                    "text",
                    "textarea",
                    "number",
                    "file",
                    "json",
                    "bool",
                    "select",
                )
                assert "default" in f
        url = "/api/studio/" + dbctx.pid + "/1"
        assert c.post(url + "/run/v100", json={"invalid": 1}).status_code == 422
        r = c.post(url + "/run/v100", data={"input": "{}"}).raise_for_status().json()
        get = url + "/runs/" + r["rid"] + "/brief.md"
        assert c.get(get).is_success
        assert c.get(url + "/history").json()[0]["rid"] == r["rid"]
        assert c.get(get.replace(dbctx.pid, "b" * 32)).status_code == 404
    f = root / dbctx.pid / "studio" / r["rid"] / "brief.md"
    backup(root, tmp_path / "test.zip")
    restore(tmp_path / "test.zip", tmp_path / "after")
    assert (tmp_path / "after" / f.relative_to(root)).read_bytes() == f.read_bytes()
    f.unlink()
    with pytest.raises(ValueError):
        backup(root, tmp_path / "broken.zip")
