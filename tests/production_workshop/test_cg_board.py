import shutil

import pytest
from fastapi.testclient import TestClient

from frametrace import cg_board
from frametrace.app import create_app


def test_catalog(tmp_path):
    rows = cg_board.catalog()
    assert [r["id"] for r in rows] == list(range(551, 651))
    assert all(
        sum(r["area"] == area for r in rows) == 20 for area in {r["area"] for r in rows}
    )
    assert rows[49]["version"] == "21.49.0" and rows[50]["version"] == "22.0.0"
    dest = tmp_path / "docs"
    shutil.copytree(cg_board.DOCS, dest)
    review = dest / "review.md"
    old = review.read_text()
    for source in (
        old.replace("22.10.0", "22.11.0"),
        old.replace("| 611 |", "| 622 |"),
        "",
    ):
        review.write_text(source)
        with pytest.raises(ValueError):
            cg_board.catalog(dest)


def test_local_catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    with TestClient(create_app(tmp_path / "projects")) as client:
        assert client.get("/api/cg/catalog").json() == cg_board.catalog()
        assert (
            client.get(
                "/api/cg/catalog", headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )


def test_ignore_performance_table_but_reject_missing_plan(tmp_path):
    folder = tmp_path / "cg"
    shutil.copytree(cg_board.DOCS, folder)
    file = folder / "fluid.md"
    original = file.read_text()
    file.write_text(original + "\n\n| 点数 | 中位耗时 | 区间 | 改善 |\n| 888 | 2.5 | 2 | 25% |\n")
    assert cg_board.catalog(folder) == cg_board.catalog()
    file.write_text(original.replace("| 序号 | 目标版本 |", "| 点数 | 耗时 |"))
    with pytest.raises(ValueError):
        cg_board.catalog(folder)
