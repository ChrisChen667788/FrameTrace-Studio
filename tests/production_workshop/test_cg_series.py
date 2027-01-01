import shutil

import pytest
from fastapi.testclient import TestClient

from frametrace import cg_board as board
from frametrace.app import create_app
from tools import cg_engineering


def test_stage_api_local_only(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    with TestClient(create_app(tmp_path / "work")) as client:
        assert (
            client.get(
                "/api/cg/stage", headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )
        rows = client.get("/api/cg/stage").json()
        assert rows == board.stage_catalog()
        assert client.get("/api/cg/next").json() == board.next_catalog()
    assert [r["id"] for r in rows] == list(range(951, 1151))
    assert len({r["node"] for r in rows}) == 200
    assert len(cg_engineering.bind(rows)) == 4
    assert board.stage_catalog(limit=1100) == rows[:150]


def test_stage_incremental_index(tmp_path):
    p = tmp_path / "cg"
    shutil.copytree(board.DOCS, p)
    last = p / "finishing-stage.md"
    last.unlink()
    assert len(board.stage_catalog(p, 1100)) == 150
    with pytest.raises(FileNotFoundError):
        board.stage_catalog(p)
    file = p / "coupling-stage.md"
    old = file.read_text()
    for value in ("test_v951_", "29.0.0"):
        file.write_text(old.replace(value, "missing"))
        with pytest.raises(ValueError):
            board.stage_catalog(p, 1000)
        assert board.next_catalog(p) == board.next_catalog()
