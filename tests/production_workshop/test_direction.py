"""Offline director checks. No local profiles, network services or live orders."""

import json
import sys
from pathlib import Path

import httpx
import pytest

from frametrace import workshop_direction as wd
from tools import direct_workshop as cli


@pytest.fixture(scope="module")
def examples():
    return [wd.sample(n)[0] for n in wd.SITUATIONS]


def draft(record):
    return {
        "title": "工艺指标怎么读",
        "layout": "columns",
        "theme": "cyan",
        "beats": [f"记录[{chr(65 + i)}]。" for i in range(len(record["cues"]))],
    }


def as_text(entries):
    return json.dumps(entries, ensure_ascii=False)


def test_grounding(examples):
    obj = {str(r["step"]): draft(r) for r in examples}
    body = wd.compile_episode(examples, as_text(obj))
    assert len(body["chapters"]) == 6
    for r, ch in zip(examples, body["chapters"], strict=True):
        assert ch["step"] == r["step"]
        for c, b in zip(r["cues"], ch["beats"], strict=True):
            assert all(c[k] == b[k] for k in ("label", "display", "value"))
            assert c["display"] in b["text"]
            assert c["display"] in wd.prompt(r)
    report = wd.review_notes(body)
    assert report["metrics"] == 14 and len(report["notes"]) == 3
    assert report["requires_review"] and not report["independent_acceptance"]


@pytest.mark.parametrize(
    "patch",
    [
        {"theme": "url"},
        {"layout": "code"},
        {"title": "实测合格证明"},
        {"beats": ["水量[A]。", "水量[A]。"]},
        {"beats": ["水量[A]。", "水量[C]。"]},
        {"beats": ["水量[A]。", "量[B]比原来多了五吨。"]},
        {"beats": ["水量[A]。", "量[B]含有12吨。"]},
        {"beats": ["水量[A]。", "回水流量[B]。"]},
        {"beats": ["水量[A]。"]},
        {"beats": "[A]"},
        {"beats": ["水量[A]。", "[B]。<script>"]},
        {"exec": True},
        {"beats": ["水量[A]。", "[B]" + "过长" * 20 + "。"]},
    ],
)
def test_reject_edited_claims_and_instructions(examples, patch):
    water = examples[2]
    with pytest.raises(ValueError):
        wd.compile_chapter(water, as_text(draft(water) | patch))


def test_chronology_and_reordered_water(examples):
    last = examples[-1]
    with pytest.raises(ValueError):
        wd.compile_chapter(
            last, as_text(draft(last) | {"beats": draft(last)["beats"][::-1]})
        )
    water = examples[2]
    valid = wd.compile_chapter(
        water, as_text(draft(water) | {"beats": ["先补[B]。", "再查[A]。"]})
    )
    assert valid["beats"][0]["label"] == "补水流量" and valid["beats"][0]["value"] == 40


def test_review_warns_work_vs_power(examples):
    record = examples[3]
    chapter = wd.compile_chapter(
        record, as_text(draft(record) | {"title": "抽汽轴功计量"})
    )
    assert wd.review_notes({"chapters": [chapter]})["notes"][0]["step"] == 431


def test_duplicate_keys_and_missing_chapter(examples):
    with pytest.raises(ValueError):
        wd.compile_episode(examples, '{"401":{}, "401":{}}')
    with pytest.raises(ValueError):
        wd.compile_episode(examples, "{}")
    with pytest.raises(ValueError):
        wd.sample(501)


@pytest.mark.parametrize(
    "code,error,n",
    [
        (429, "insufficient_quota", 2),
        (429, "rate_limit_exceeded", 1),
        (401, "invalid_api_key", 1),
        (307, "move", 1),
        (503, "service", 1),
        (429, "unknown", 1),
    ],
)
def test_only_true_quota_failure_can_switch(code, error, n):
    calls = []

    def dispatch(req):
        assert str(req.url) == cli.ENDPOINT
        payload = json.loads(req.content)
        assert payload["store"] is False and payload["model"] == cli.MODEL
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(
                code, json={"error": {"code": error, "message": "private"}}
            )
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "model": cli.MODEL,
                "usage": {"total_tokens": 5, "note": "private"},
                "output": [
                    {"type": "reasoning", "content": []},
                    {
                        "type": "message",
                        "content": [{"type": "output_text", "text": "ok"}],
                    },
                ],
            },
        )

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as http:
        log, data = cli.run(http, ["fixtureA", "fixtureB"], "教学")
    assert len(calls) == n and "private" not in str(log) and "fixture" not in str(log)
    assert data == ("ok" if n == 2 else None)


@pytest.mark.parametrize(
    "reply",
    [
        None,
        {"status": "incomplete", "model": cli.MODEL},
        {"status": "completed", "model": "other"},
    ],
)
def test_no_silent_model_substitution(reply):
    def dispatch(req):
        if reply is None:
            raise httpx.ConnectTimeout("private")
        return httpx.Response(200, json=reply)

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as http:
        log, data = cli.run(http, ["fixtureA", "fixtureB"], "trial")
    assert data is None and len(log) == 1 and "private" not in str(log)


def test_profile_matching():
    stub = {"url": cli.ENDPOINT, "id": "demo", "apiKey": "sk-" + "fixture"}
    assert cli.selected([stub], "demo") == stub["apiKey"]
    for choices in (
        [],
        [stub, stub],
        [stub | {"url": "https://example.invalid/v1"}],
        [stub | {"id": "other"}],
    ):
        with pytest.raises(ValueError):
            cli.selected(choices, "demo")


def test_default_preview_replay_no_profile(monkeypatch, tmp_path, examples):
    def forbidden():
        pytest.fail("offline mode touched a profile")

    monkeypatch.setattr(Path, "home", forbidden)
    out = tmp_path / "preview"
    monkeypatch.setattr(sys, "argv", ["direct", str(out)])
    cli.main()
    assert (out / "prompt.txt").read_text() == wd.episode_prompt(examples)
    assert not (out / "validated.json").exists()
    with pytest.raises(SystemExit):
        cli.main()
    plan = tmp_path / "test.json"
    plan.write_text(as_text({str(r["step"]): draft(r) for r in examples}))
    target = tmp_path / "replay"
    monkeypatch.setattr(sys, "argv", ["direct", str(target), "--replay", str(plan)])
    cli.main()
    assert json.loads((target / "review.json").read_text())["metrics"] == 14
    assert json.loads((target / "run.json").read_text())["mode"] == "replay"
