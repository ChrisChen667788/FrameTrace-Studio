"""Fixtures contain synthetic values, no customer evidence."""

import hashlib
import itertools
import json
from copy import deepcopy

import pytest

from frametrace.advisor.cases import ACTIONS


def case(key):
    item = ACTIONS[key]
    return deepcopy(item["example"]), item["run"]


@pytest.mark.parametrize("key", ACTIONS)
def test_cases_contract(key):
    d, run = case(key)
    first = run(d)
    assert first["ok"] is True
    assert json.loads(json.dumps(first, allow_nan=False)) == first == run(d)
    assert d == ACTIONS[key]["example"]
    for required in ACTIONS[key]["requires"]:
        with pytest.raises(ValueError):
            run({k: v for k, v in d.items() if k != required})


def test_power_origins():
    d, run = case("power_origins")
    r = run(d)
    assert r["warning"] and r["counts"] == {"measured": 1, "assumed": 1}
    assert "教学假设" in r["subjects"]["课堂"][0]["caption"]
    claim = d["claims"][1]
    for field, val in [("kind", "measured"), ("subject", "园区甲"), ("source", "none")]:
        with pytest.raises(ValueError):
            run(dict(d, claims=[dict(claim, **{field: val})]))


def test_power_balance():
    d, run = case("power_balance")
    expected = {
        "ok": True,
        "unit": "MWh",
        "net": "95.5",
        "locked": "44.25",
        "exposure": "51.25",
    }
    assert run(d) == expected == run(dict(d, load=100, self_used="4.5", basis="gross"))
    for kwargs in [
        {"self_used": 10},
        {"locked": 100},
        {"locked": True},
        {"basis": "gross"},
        {"unit": "MW"},
        {"locked": "NaN"},
    ]:
        with pytest.raises(ValueError):
            run(dict(d, **kwargs))


def test_power_stress():
    d, run = case("power_stress")
    row = run(d)["scenarios"][1]
    assert row == {
        "id": "高",
        "delta_cny_per_mwh": "65",
        "max_open_mwh": "13.5",
        "gap_mwh": "37.75",
        "extra_cny": "3331.25",
        "over_budget_cny": "2431.25",
    }
    for kwargs in [
        {"forecast": 320},
        {"step_mwh": 0},
        {"budget_cny": -1},
        {"unit": "USD"},
    ]:
        with pytest.raises(ValueError):
            run(dict(d, **kwargs))


def test_power_story():
    d, run = case("power_story")
    r = run(d)
    assert r["remaining"] == "21.25" and r["unfilled"] == "10"
    cuts = r["cuts"]
    assert cuts[0]["start"] == 0 and cuts[-1]["end"] == 900
    assert all(
        a["order"] == b["order"] == d["order"] and a["end"] == b["start"]
        for a, b in itertools.pairwise(cuts)
    )
    assert run(dict(d, filled=0, price=None))["remaining"] == "51.25"
    for kwargs in [{"filled": 41}, {"price": None}, {"filled": 0}, {"frames": 100}]:
        with pytest.raises(ValueError):
            run(dict(d, **kwargs))


def test_power_fanout():
    d, run = case("power_fanout")
    nodes = d["nodes"]
    d["changed"].append("sheet")
    nodes.append({"id": "stable", "layer": "题图", "parents": []})
    assert [x["state"] for x in run(d)["order"]] == ["rebuild"] * 4 + ["keep"]
    nodes[2]["locked"] = True
    r = run(d)
    assert not r["ok"] and [x["state"] for x in r["order"]][-3:] == [
        "locked",
        "blocked",
        "keep",
    ]
    for p in ["S2", "missing"]:
        nodes[0]["parents"] = [p]
        with pytest.raises(ValueError):
            run(d)
    with pytest.raises(ValueError):
        run(dict(d, nodes=nodes + [nodes[1]]))


def test_power_retime():
    d, run = case("power_retime")
    r = run(d)
    assert r["frames"] == 60 and "00:00:01,001 --> 00:00:01,980" in r["srt"]
    c = d["chapters"][0]
    for cues in [
        [],
        c["cues"] * 2,
        [{"start": 0, "end": 48001, "line": "越界"}],
        [{"start": 0, "end": 10, "line": "短"}],
    ]:
        c["cues"] = cues
        with pytest.raises(ValueError):
            run(d)


def test_power_sync():
    d, run = case("power_sync")
    r = run(dict(d, container_ms=1002))
    assert (
        r["ok"] and r["decoded_tail_samples"] == "128" and r["container_ms"] == "1002"
    )
    assert not run(dict(d, joined_pcm="f" * 64))["ok"]
    packets = d["audio"]["packets"]
    packets[0]["duration"] = 127
    assert run(d)["audio_discontinuities"] == [1] and not run(d)["ok"]
    packets[0]["duration"] = 128
    packets[1]["duration"] = 47952
    assert run(d)["audio_minus_video_ms"] == "-1" and not run(d)["ok"]
    packets[1]["duration"] = -1
    with pytest.raises(ValueError):
        run(d)


def test_power_patch():
    d, run = case("power_patch")
    r = run(dict(d, fps="30000/1001"))
    assert r["edits"] == [[42, 75]]
    s = r["segments"]
    assert s[0]["samples"][1] == s[1]["samples"][0] == 67267
    assert s[1]["samples"][1] == s[2]["samples"][0] == 120120
    for v in [[[0, 1]], [[100, 241]], [[42, 42]]]:
        with pytest.raises(ValueError):
            run(dict(d, edits=v))


def test_power_compare():
    d, run = case("power_compare")
    r = run(d)
    assert r["ok"] and r["changed"] == 1 and r["first_bad"] is None
    assert (
        r["manifests"]["source"] == hashlib.sha256(bytes.fromhex("a" * 192)).hexdigest()
    )
    d["patch"][:2] = ["d" * 64, "a" * 64]
    r = run(d)
    assert (
        not r["ok"]
        and r["first_bad"] == 0
        and r["counts"] == {"missed": 1, "cold": 2, "outside": 1}
    )
    with pytest.raises(ValueError):
        run(dict(d, cold=[]))


def test_power_handoff():
    d, run = case("power_handoff")
    assert run(d)["ok"]
    f = d["actual"]
    for v in ["../movie", "/abs", "lesson/./file", "lesson/a:b", f[0]["path"]]:
        with pytest.raises(ValueError):
            run(dict(d, actual=[*f, dict(f[0], path=v)]))
    f.pop()
    f[1]["sha"] = "a" * 64
    f.append(dict(f[0], path="extra"))
    r = run(dict(d, use="转用", title="更名"))
    assert not r["ok"] and all(
        r[k] for k in ("extra", "missing", "drift", "renamed", "unauthorized")
    )


def test_bank_anchor():
    d, run = case("bank_anchor")
    assert run(d)["anchors"][0]["location"] == "P1R1"
    loc = d["locations"]
    loc.append(dict(loc[0], id="L2"))
    assert run(d)["review"][0]["reason"] == "ambiguous"
    q = d["quotes"][0]
    q["selection"] = "L2"
    assert run(d)["ok"]
    loc[1]["second"] = "不同提取结果"
    assert run(d)["review"][0]["reason"] == "disagree"
    q["page"] = 2
    with pytest.raises(ValueError):
        run(d)
    del q["selection"]
    assert run(d)["review"][0]["reason"] == "missing"


def test_bank_rules():
    d, run = case("bank_rules")
    rule = d["rules"][0]
    assert run(d)["steps"][0]["ids"] == ["R1"]
    assert not run(dict(d, role="student"))["ok"]
    assert not run(dict(d, at=rule["until"]))["ok"]
    assert not run(dict(d, rules=[dict(rule, approved=False)]))["ok"]
    other = dict(rule, id="R2", step="另一操作", priority=1)
    d["rules"].append(other)
    assert run(d)["omitted"] == ["R2"]
    other["priority"] = 2
    with pytest.raises(ValueError):
        run(d)
    with pytest.raises(ValueError):
        run(dict(d, at="2025-01-10T10:00:00"))
    with pytest.raises(ValueError):
        run(dict(d, rules=[dict(rule, until=rule["from"])]))


def test_bank_replay():
    d, run = case("bank_replay")
    e = d["events"][0]
    assert run(d) == run(dict(d, at=e["visible"])) and run(d)["state"] == "已确认"
    for kwargs in [
        {"role": "training"},
        {"ticket": "T2"},
        {"at": "2025-01-05T17:59:59Z"},
        {"events": [dict(e, visible=None)]},
    ]:
        assert run(dict(d, **kwargs)) == {"ok": True, "state": "待确认", "timeline": []}
    for entry in [
        dict(e),
        dict(e, id="E2", state="撤销"),
        dict(e, id="E3", visible="2025-01-01T00:00:00Z"),
    ]:
        with pytest.raises(ValueError):
            run(dict(d, events=[e, entry]))


def test_bank_day():
    from datetime import date, timedelta

    d, run = case("bank_day")
    assert run(d)["business_day"] == "2025-01-04"
    assert run(dict(d, open=[]))["business_day"] == "2025-01-03"
    assert run(dict(d, at="2025-01-06T03:00:00+08:00"))["business_day"] == "2025-01-06"
    with pytest.raises(ValueError):
        run(dict(d, closed=d["open"]))
    with pytest.raises(ValueError):
        run(
            dict(
                d,
                open=[],
                closed=[str(date(2025, 1, 5) - timedelta(days=i)) for i in range(32)],
            )
        )


def test_bank_resolve():
    d, run = case("bank_resolve")
    p = d["plans"][0]
    assert run(d)["action"] == "核对本期范围"
    assert run(dict(d, intent="whole"))["action"] == "核对整笔范围"
    assert not run(dict(d, card="C2"))["candidates"]
    with pytest.raises(ValueError):
        run(dict(d, customer=""))
    d["plans"].append(dict(p, id="P2", prior="processed"))
    assert run(d)["action"] == "补问计划编号"
    assert run(dict(d, plan="P2"))["action"] == "已办理，复核回执"
    assert run(dict(d, plan="P2", intent="consult"))["action"] == "只读咨询"


def test_bank_retries():
    d, run = case("bank_retries")
    a, b, c = d["attempts"]
    d["attempts"].extend(
        [c, dict(a, payload="v2"), dict(b, can_read=False), dict(c, can_create=False)]
    )
    out = run(d)["outcomes"]
    assert [x["state"] for x in out] == [
        "created",
        "reused",
        "occupied",
        "occupied",
        "conflict",
        "restricted",
        "denied",
    ]
    assert out[0]["receipt"] == out[1]["receipt"] and not any(
        "receipt" in x for x in out[2:]
    )
    del a["resource"]
    with pytest.raises(ValueError):
        run(d)


def test_bank_late():
    d, run = case("bank_late")
    old, current = d["results"]
    assert run(d)["accepted"]
    assert run(dict(d, results=[old, dict(old, session="S2")])) == {
        "ok": True,
        "state": "pending",
        "accepted": False,
        "discarded": 2,
    }
    for v in [
        dict(current, context="C2"),
        dict(current, revision=3),
        dict(current, state="suggested"),
    ]:
        with pytest.raises(ValueError):
            run(dict(d, results=[current, v]))
    with pytest.raises(ValueError):
        run(dict(d, live=False))


def test_bank_quiz():
    d, run = case("bank_quiz")
    q = d["questions"][0]
    q.update(notes="讲师备注", eventlog=["不外发"])
    t = run(dict(d, role="teacher"))
    assert t["explanations"] == [{"id": q["id"], "answer": "A", "basis": q["basis"]}]
    assert run(d) == {
        "ok": True,
        "questions": [{"id": q["id"], "prompt": q["prompt"], "options": q["options"]}],
    }
    for kwargs in [
        {"answer": "X"},
        {"prompt": "正确答案 A"},
        {"prompt": "待确认"},
        {"options": [q["options"][0], {"id": "C", "label": "待确认"}]},
    ]:
        with pytest.raises(ValueError):
            run(dict(d, questions=[dict(q, **kwargs)]))


def test_bank_leaks():
    d, run = case("bank_leaks")
    assert run(d)["ok"]
    for sample in [
        {"aＮsＷer": "A"},
        ["答\u200b案"],
        "dir/teA_chEr.HTML",
        "示　例内部标识",
        {"log": {"event_log": "x"}},
    ]:
        r = run(dict(d, package=[sample]))
        assert (
            not r["ok"] and r["positions"] and set(r) == {"ok", "positions", "checked"}
        )
    tree = []
    for _ in range(18):
        tree = [tree]
    with pytest.raises(ValueError):
        run(dict(d, package=tree))


def test_bank_reopen():
    d, run = case("bank_reopen")
    for field in ("student", "teacher", "manifest"):
        d[field].append(dict(d[field][0], id="Q2", question_sha="a" * 64))
    assert run(d)["ok"]
    s = d["student"]
    for rows in [s[:1], s[::-1], [*s[:-1], dict(s[-1], answer_sha="d" * 64)]]:
        assert not run(dict(d, student=rows))["ok"]
    d["teacher"][1]["answer_sha"] = "b" * 64
    assert run(d)["issues"] == [{"id": "Q2", "role": "teacher", "error": "answer_sha"}]


def test_cases_batch_and_leakage_guards():
    d, run = case("power_compare")
    batch = dict(d, first_frame=3000, edits=[])
    result = run(batch)
    assert result["first_bad"] == 3001 and result["frame_range"] == [3000, 3003]
    assert run(dict(batch, source=batch["cold"]))["ok"]
    d, run = case("power_sync")
    d["video"]["packets"] = [{"pts": 1, "duration": 29}]
    assert run(d)["video_discontinuities"] == [0]
    d, run = case("power_handoff")
    d["actual"][0]["path"] = d["actual"][0]["path"].upper()
    assert run(d)["drift"]
    d, run = case("bank_reopen")
    d["manifest"].append(
        {
            "id": "Q2",
            "question_sha": "c" * 64,
            "answer_sha": d["manifest"][0]["question_sha"],
        }
    )
    with pytest.raises(ValueError):
        run(d)
    d, run = case("bank_quiz")
    d["questions"][0]["prompt"] = "提示，选 Ａ。"
    with pytest.raises(ValueError):
        run(d)
