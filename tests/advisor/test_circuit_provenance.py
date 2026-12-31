"""Cross-check exported local artwork and rollback, using fresh test projects."""

from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from frametrace.slurry_balance import example

from .conftest import new_project
from .test_circuit_review import request_body, worksheet
from .test_integration import post
from .test_slurry_review import file, prepare, source


def exported_text(client, pid, row, name):
    doc = ET.fromstring(file(client, pid, row, name).content)
    assert not doc.findall(".//{*}script")
    return "".join(t.text or "" for t in doc.iter("{http://www.w3.org/2000/svg}text"))


def different_shift(client, pid, name):
    data = example()
    for stream in data["streams"]:
        stream.update(
            condition=name, start="2026-01-02T01:00:00Z", end="2026-01-02T01:20:00Z"
        )
    return post(client, pid, "slurry", prepare(source(client, pid, data)))


def test_balance_artwork_identifies_condition_without_meter_locations(client, pid):
    condition = "班组 <A&B> · 测试" + "甲" * 50
    row = different_shift(client, pid, condition)
    text = exported_text(client, pid, row, "balance.svg")
    assert condition in text
    assert "教学表 A 第 1 行" not in text


@pytest.mark.parametrize("name", ["motion.svg", "still.svg"])
def test_equal_numbers_different_shift_cannot_reuse_identical_artwork(
    client, pid, name
):
    body = request_body(client, pid)
    old = post(client, pid, "circuit", body)
    condition = "甲 <A&B> 班"
    new_review = different_shift(client, pid, condition)
    body["binding"]["review"] = new_review["rid"]
    new = post(client, pid, "circuit", body)
    previous = exported_text(client, pid, old, name)
    current = exported_text(client, pid, new, name)
    assert previous != current
    material = new["result"]["data"]["material"]
    assert all(
        material[k] in current for k in ("condition", "start", "end", "boundary")
    )
    assert material["basis"][:16] in current
    assert "教学示例 A" in previous and "教学示例 A" not in current
    assert "教学表 A 第 1 行" not in current
    assert exported_text(client, pid, old, name) == previous


def test_same_sender_returns_have_distinct_questions_with_visible_labels(client, pid):
    body = request_body(client, pid)
    body["binding"] = None
    body["flow"]["recycle"] = [["float", "separator"], ["float", "mill"]]
    row = post(client, pid, "circuit", body)
    report = row["result"]["data"]
    text = exported_text(client, pid, row, "motion.svg")
    questions = report["quiz"]
    assert len({q["question"] for q in questions}) == len(questions) == 2
    for i, q in enumerate(questions, 1):
        cue = next(c for c in report["cues"] if c["key"] == q["cue"])
        label = f"返料 {i}"
        assert all(
            label in value
            for value in (text, q["question"], cue["screen"], cue["spoken"])
        )
        assert q["answer"] == cue["to"] and cue["to"] not in q["question"]


def test_invalid_graph_must_not_persist_untested_foreign_receipts(client, pid):
    body = request_body(client, pid)
    body["flow"]["recycle"][0].reverse()
    before = post(client, pid, "circuit", body)
    assert not before["result"]["data"]["audit"]["ok"]
    bad = deepcopy(body)
    bad["binding"]["review"] = worksheet(client, new_project(client))["rid"]
    post(client, pid, "circuit", bad, 422)
    assert (
        client.get(f"/api/studio/{pid}/1/history?op=circuit").json()[0]["rid"]
        == before["rid"]
    )
