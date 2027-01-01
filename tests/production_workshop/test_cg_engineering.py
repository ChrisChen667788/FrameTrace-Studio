import shutil
from xml.etree import ElementTree as E

import pytest
from fastapi.testclient import TestClient

from frametrace import cg_board as board
from frametrace.app import create_app
from tools import cg_engineering as tool


def test_batch_bindings():
    rows = board.next_catalog()
    assert len(tool.bind(rows)) == 4
    assert len({r["node"] for r in rows}) == len(rows) == 200
    assert [r["id"] for r in rows] == list(range(751, 951))
    assert board.next_catalog(limit=900) == rows[:150]


def test_isolated_boundaries(tmp_path):
    r = tmp_path / "cg"
    shutil.copytree(board.DOCS, r)
    (r / "delivery-next.md").unlink()
    assert len(board.next_catalog(r, 900)) == 150
    with pytest.raises(FileNotFoundError):
        board.next_catalog(r)
    first = r / "assembly-next.md"
    value = first.read_text()
    for changed in (
        value.replace("25.0.0", "25.1.0"),
        value.replace("test_v751_", "test_v752_"),
        value.replace("| 751 |", "| 753 |"),
    ):
        first.write_text(changed)
        with pytest.raises(ValueError):
            board.next_catalog(r, 800)


def test_local_only(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    with TestClient(create_app(tmp_path / "projects")) as client:
        assert client.get("/api/cg/next").json() == board.next_catalog()
        assert (
            client.get(
                "/api/cg/next", headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )
        assert len(client.get("/api/cg/production").json()) == 100
        assert len(client.get("/api/cg/catalog").json()) == 100


def test_unsafe_doc():
    html = tool.page([{"title": "</script><script>bad()"}])
    assert "<script>bad()" not in html and 'src="engineering.js"' not in html


@pytest.mark.parametrize(
    "issue", ["skipped", "failure", "error", "duplicate", "absent"]
)
def test_incomplete(tmp_path, issue):
    s = E.Element("testsuite")
    f = tmp_path / "suite.xml"
    tag = {"classname": "tests.demo", "name": "test_v751_demo"}
    if issue != "absent":
        case = E.SubElement(s, "testcase", tag)
        if issue == "duplicate":
            E.SubElement(s, "testcase", tag)
        else:
            E.SubElement(case, issue)
    E.ElementTree(s).write(f)
    with pytest.raises(ValueError):
        tool.read_suite(f, [{"node": "tests/demo.py::test_v751_demo"}])
