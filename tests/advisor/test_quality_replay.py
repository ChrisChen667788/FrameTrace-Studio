"""Closed-loop regression for the independently specified 82/83 test transitions."""

import hashlib
import json

import pytest

from tools import decision_quality_replay as replay

PIN = "759050a375cbbf736aeb9118da0b086039897880234ff3aef9b35f7f31371b74"


def test_corpus_freezes_all_expectations_before_routing(tmp_path):
    path = tmp_path / "tasks.json"
    assert replay.freeze(path) == PIN
    deck = replay.read_corpus(path, PIN)
    assert deck["groups"] == 100
    assert len({case["id"] for case in deck["cases"]}) == 111
    with pytest.raises(FileExistsError):
        replay.freeze(path)
    deck["cases"][0]["actions"][0]["expect"]["status"] = "matched"
    raw = replay.encoded(deck)
    path.write_bytes(raw)
    with pytest.raises(ValueError, match="摘要不符"):
        replay.replay(path, PIN, tmp_path / "result")
    with pytest.raises(ValueError, match="内置题集"):
        replay.replay(path, hashlib.sha256(raw).hexdigest(), tmp_path / "result")
    assert not (tmp_path / "result").exists()


def test_permission_requires_a_denial_with_explicit_grounds():
    for receipt in (
        {"http": 200, "status": "matched", "reason": "权限不足"},
        {"http": 500, "reason": "权限不足"},
        {"http": 422, "reason": "其他参数无效"},
        {"http": 200, "status": "blocked", "reason": "风格不符"},
    ):
        assert replay.check({"rights": True}, receipt, []) == ["rights"]
    for receipt in (
        {"http": 200, "status": "blocked", "reason": "来源已撤回"},
        {"http": 422, "reason": "授权失效"},
    ):
        assert replay.check({"rights": True}, receipt, []) == []


def test_replay_uses_isolated_workspaces_and_never_counts_as_acceptance(tmp_path):
    path = tmp_path / "small.json"
    pin = replay.freeze(path, 1)
    result = tmp_path / "report"
    report = replay.replay(path, pin, result)
    assert report["corpus_sha256"] == pin
    assert report["independent_acceptance"] is False and report["synthetic"] is True
    assert report["scope_failed"] == 0 and report["cases"] == 12
    # Preserve the old expectation in the frozen evidence. Today a manual
    # estimate cannot release a budget hold on supplied production inputs.
    delta = json.loads((result / "errors.json").read_bytes())
    assert report["failed_cases"] == ["feedback-budget"], delta
    assert report["failed_requests"] == len(delta) == 1
    row = delta[0]
    assert row["seq"] == 11 and row["errors"] == ["status"]
    assert row["expected"]["status"] == "matched"
    assert row["observed"]["status"] == "blocked"
    assert "来源" in row["observed"]["reason"]
    assert row["observed"]["total"] == 87
    log = [
        json.loads(row)
        for row in (result / "transcript.jsonl").read_bytes().splitlines()
    ]
    assert len(log) == sum(report["requests"].values()) == 113
    assert [item for item in log if item["errors"]] == delta
    assert [row["op"] for row in log].count("execute_prior") == 1
    with pytest.raises(FileExistsError):
        replay.replay(path, pin, result)
