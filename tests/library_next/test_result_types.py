"""A retest slot, a declared file and a returned record have distinct meanings."""

import pytest

from frametrace.library_next import _entry, catalog, examples, run
from frametrace.studio_ops import v310


def test_special_windows_are_searchable_without_assigning_legacy_targets():
    unlinked = {r["id"]: r for r in catalog()["items"] if not r["target"]}
    assert {k: v["special_review"]["version"] for k, v in unlinked.items()} == {
        "n075": "9.16.0",
        "n076": "9.16.0",
        "v310": "9.16.0",
        "x511": "10.14.0",
        "n096": "10.23.0",
        "v512": "11.4.0",
        "v513": "11.5.0",
        "v514": "11.5.0",
        "n089": "11.5.0",
        "n091": "11.5.0",
    }
    q = examples()[93] | {"domain": "", "version": "待关联", "query": "", "compare": []}
    assert run(93, q)["count"] == 10
    assert run(93, q | {"query": "11.5.0"})["count"] == 4
    assert run(93, q | {"query": "预留"})["count"] == 3
    assert run(93, q | {"query": "n096", "version": "10.23.0"})["count"] == 0
    assert not any(v["independent_acceptance"] for v in unlinked.values())


def test_return_only_tools_do_not_gain_phantom_files():
    records = catalog()["items"]
    assert len(records) == 232
    assert sum(bool(t["result_hint"]) for t in records) == 16
    assert all(bool(t["result_hint"]) != bool(t["output_hints"]) for t in records)
    assert {t["id"]: t["output_hints"] for t in records if t["output_writer"]} == {
        "n046": ["timeline.json"],
        "v206": ["gasket.glb", "gasket.json", "gasket.step"],
        "v408": ["transition.mp4"],
    }
    q = examples()[93] | {"query": "独立课程草稿", "domain": ""}
    assert "v112" in [v["id"] for v in run(93, q)["matches"]]


@pytest.mark.parametrize(
    "bad",
    [
        {"名称": "prior title"},
        {"本轮复核版本": "invalid"},
        {"本轮执行状态": "已验收"},
        {"计划目标版本": "11.1.0"},
    ],
)
def test_review_does_not_inherit_invalid_or_stale_metadata(bad):
    row = {
        "名称": v310.SPEC["title"],
        "适用类型": v310.SPEC["kind"],
        "本轮排程来源": "新增专项复测窗口",
        "本轮复核版本": "9.16.0",
        "本轮执行状态": "待本轮复核",
    } | bad
    result = _entry("v310", v310, row, [])
    assert result["special_review"] is None
    assert not result["independent_acceptance"]
