"""Source archives must preserve search without carrying a private ledger."""

import pytest

from frametrace import library_next as library
from frametrace.library_next.routes import ROUTES, navigation


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "APPENDIX", tmp_path / "absent.csv")
    library._catalog.cache_clear()
    library._index.cache_clear()
    try:
        yield library.catalog()
    finally:
        library._catalog.cache_clear()
        library._index.cache_clear()


def test_archive_navigation_is_not_evidence(archive):
    assert not archive["history_available"]
    assert len(ROUTES) == len(archive["items"]) == 232
    assert sum(bool(x["target"]) for x in archive["items"]) == 222
    assert sum(bool(x["special_review"]) for x in archive["items"]) == 10
    for item in archive["items"]:
        assert bool(item["target"]) != bool(item["special_review"])
        assert item["history"]["state"] == "未附记录"
        assert item["history"]["count"] == 0 and not item["independent_acceptance"]
        assert not item["history"]["ticket"]
    q = library.examples()[93] | {
        "domain": "", "version": "待关联", "query": "预留", "compare": []
    }
    assert library.run(93, q)["count"] == 3


def test_renamed_tools_cannot_inherit_a_slot():
    title, kind, *_ = ROUTES["v310"]
    assert not navigation("v310", {"title": title + "x", "kind": kind})
    assert not navigation("v310", {"title": title, "kind": "other"})
    assert not navigation("unknown", {})


def test_route_labels_match_the_optional_index():
    # No external files are needed by public builds.
    history = library._historical(library.APPENDIX)
    for k, (title, kind, *_) in ROUTES.items():
        row = navigation(k, {"title": title, "kind": kind})
        assert row
        if history:
            assert all(history[k][field] == value for field, value in row.items() if field != "名称")
            # The ledger retains original names. Current labels can add a subtitle.
            assert title == history[k]["名称"] or title.startswith(history[k]["名称"] + " · ")
