import json
import subprocess
import sys
from pathlib import Path

import pytest

from tools.field_summary import IDS, summarize


def export(*rows, code="P-01", group="novice"):
    return {
        "schema": "frametrace.field.v1",
        "collection": "manual",
        "independentVerification": False,
        "deviceEvidence": "self_reported",
        "rehearsal": group == "rehearsal",
        "meta": {"code": code, "cohort": group},
        "tasks": [[i, "名称", "说明"] for i in IDS],
        "records": list(rows),
        "drafts": {"A5": {"fields": {"result": "完成"}}},
    }


def row(task, result="完成", duration=500, **extra):
    return {
        "id": task,
        "result": result,
        "steps": 3,
        "errors": 0,
        "helps": 0,
        "evidence": "E-4",
        "started": 1000,
        "ended": 1000 + duration,
        "elapsedMs": duration if result != "未执行" else None,
        **extra,
    }


def test_cohorts_denominators_and_retries():
    novice = export(
        row("A1", "放弃", 100, errors=2, helps=2, evidence="NONE"),
        row("A1", "完成", 800),
        row("A2", "未执行"),
        row("A3", "未完成", 300),
        row("A4", "完成", 200, evidence=""),
        row("B6", "完成", 900),
    )
    pro = export(row("A1"), code="P-02", group="professional")
    report = summarize([novice, pro, export(row("A1"), code="DEMO", group="rehearsal")])
    assert (
        report["formalParticipants"] == 2 and report["rehearsal"]["participants"] == 1
    )
    assert report["formal"]["professional"]["common"]["first"]["completionRate"] == 1
    group = report["formal"]["novice"]
    common = group["common"]
    assert common["assigned"] == 5 and common["unfilled"] == 1 and common["notRun"] == 1
    first = common["first"]
    assert first["attempted"] == 3 and first["abandoned"] == first["incomplete"] == 1
    assert first["elapsedMs"] == {"n": 3, "p50": 200, "p95": 300}
    assert first["helpRate"] == first["completionRate"] == 0.333333
    assert first["missingEvidence"] == 2 and first["completedWithoutEvidence"] == 1
    assert first["helpEvents"] == first["failureEvents"] == 2 and first["steps"] == 9
    assert common["retests"]["completed"] == common["retakenTasks"] == 1
    assert group["advanced"]["first"]["attempted"] == 1
    assert (
        report["deviceEvidence"] == "self_reported"
        and report["independentVerification"] is False
    )


def test_nonattempts_do_not_become_retests():
    task = summarize([export(row("A1", "未执行"), row("A1"))])["formal"]["novice"][
        "tasks"
    ]["A1"]
    assert task["extraRecords"] == 1 and task["retakenTasks"] == 0
    assert task["first"]["completed"] == 1 and task["retests"]["completionRate"] is None


def test_duplicate_code_even_with_case_difference():
    with pytest.raises(ValueError, match="重复"):
        summarize([export(), export(code="p-01", group="professional")])


@pytest.mark.parametrize(
    "bad",
    [
        {"rehearsal": True},
        {"deviceEvidence": "verified"},
        {"independentVerification": True},
        {"tasks": []},
        {"records": [row("A1", steps=-4)]},
        {"records": [row("A1", elapsedMs=25)]},
    ],
)
def test_invalid_sources(bad):
    with pytest.raises(ValueError):
        summarize([export() | bad])


def test_rehearsal_file_does_not_generate_real_samples(tmp_path):
    path = tmp_path / "demo.json"
    out = tmp_path / "summary.json"
    path.write_text(json.dumps(export(row("B5", notes="private"), group="rehearsal")))
    script = Path(__file__).resolve().parents[2] / "tools" / "field_summary.py"
    subprocess.run([sys.executable, script, path, "--out", out], check=True)
    report = json.loads(out.read_text())
    assert "private" not in out.read_text() and "P-01" not in out.read_text()
    assert report["formalParticipants"] == 0
    assert report["formal"]["professional"]["tasks"]["B5"]["first"]["helpRate"] is None
    assert report["rehearsal"]["advanced"]["first"]["completed"] == 1
