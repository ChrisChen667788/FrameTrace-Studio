import sqlite3
from contextlib import closing
from copy import deepcopy

import pytest

from frametrace.decision_next import examples, journal, run


def data(n):
    return examples()[n]


def test_81_increment():
    r = run(81, data(81))
    assert r["orders"] == {"a": "received"} and not r["dispatched"] and not r["issues"]


def test_81_negative():
    d = data(81)
    d["events"][3:3] = [
        {"endpoint": "local", "op": "enqueue", "order": str(i)} for i in range(500)
    ]
    r = run(81, d)
    assert len(r["issues"]) == 500 and r["orders"] == {"a": "received"}


def test_81_rollback():
    d = data(81)
    d["events"][-2]["business"] = False
    assert run(81, d)["state"] == "blocked"
    d["events"][-2]["business"] = True
    assert run(81, d)["journal"][-1]["phase"] == "ready"


def test_82_increment():
    r = run(82, data(82))
    assert r["original"] == ["A", "B"] and r["ranking"] == ["B", "A"]


def test_82_negative():
    for i in range(100):
        d = data(82)
        d["query"][("project", "stage", "user", "evidence", "task")[i % 5]] = f"银行{i}"
        assert run(82, d)["ranking"] == ["A", "B"]


def test_82_rollback():
    d = data(82)
    d["feedback"] = []
    assert run(82, d)["recommendation"] == "A"


def test_83_increment():
    d = data(83)
    r = run(83, d)
    assert r["ranking"] == ["B"] and not r["global_bans"]
    d["feedback"][0]["reason"] = "permission"
    assert run(83, d)["recommendation"] is None


def test_83_negative():
    d = data(83)
    d["feedback"].append(dict(d["feedback"][0], candidate="B", reason="budget"))
    assert run(83, d)["state"] == "blocked"


def test_83_rollback():
    d = data(83)
    d["query"]["project"] = "银行"
    assert run(83, d)["recommendation"] == "A"


def test_84_increment(tmp_path):
    first, undo = data(84)["events"]
    for i in range(100):
        with closing(sqlite3.connect(tmp_path / "undo.db")) as db:
            journal(db, str(i), [first])
        with closing(sqlite3.connect(tmp_path / "undo.db")) as db:
            r = journal(db, str(i), [undo])
            assert r["events"][-1]["restore"] == "A" and not r["refunded"]


def test_84_negative():
    d = data(84)
    d["events"][0]["action"] = "order"
    with pytest.raises(ValueError, match="订单"):
        run(84, d)


def test_84_rollback():
    with closing(sqlite3.connect(":memory:")) as db:
        a, b = data(84)["events"]
        journal(db, "x", [a])
        with pytest.raises(ValueError, match="重复"):
            journal(db, "x", [b, dict(b, id="z")])
        assert len(journal(db, "x", [b])["events"]) == 2


def test_85_increment():
    d = data(85)
    d["terms"][0]["brand"] = True
    d["sentences"] *= 30
    r = run(85, d)
    assert [q["index"] for q in r["lines"]] == list(range(1, 31)) and not r[
        "audio_checked"
    ]


def test_85_negative():
    for alias in ["付款", "ＡＣＣＯＵＮＴ", "授权", "13900000000"]:
        d = data(85)
        d["terms"][0]["aliases"] = [alias]
        with pytest.raises(ValueError):
            run(85, d)


def test_85_rollback():
    d = data(85)
    d["terms"].append(dict(d["terms"][0], id="other", aliases=["ｑ"]))
    assert run(85, d)["issues"]
    d["terms"].pop()
    assert not run(85, d)["issues"]


def test_86_increment():
    d = data(86)
    d["plugins"].append(
        dict(d["plugins"][0], id="second", requires=["renderer"], aliases=["分镜"])
    )
    assert run(86, d)["active"] == ["renderer", "second"]


def test_86_negative():
    for change in [
        {"requires": ["renderer"]},
        {"permissions": ["admin"]},
        {"epoch": 1},
        {"max": 1},
    ]:
        d = data(86)
        d["plugins"][0].update(change)
        assert run(86, d)["isolated"] == ["renderer"]


def test_86_rollback():
    d = data(86)
    d["plugins"].append(dict(d["plugins"][0], id="two"))
    assert run(86, d)["active"] == d["previous"]


def test_87_increment():
    assert run(87, data(87))["audit"][0]["projection"] == {"title": "审片"}


def test_87_negative():
    for k in ["project", "tenant", "role", "recipient", "channel", "op", "epoch"]:
        d = data(87)
        d["requests"][0][k] = {"channel": "invite", "epoch": 1}.get(k, "外部")
        assert not run(87, d)["audit"][0]["projection"]


def test_87_rollback():
    d = data(87)
    d["grants"][0]["revoked"] = True
    assert run(87, d)["issues"] and not run(87, d)["sent"]


def test_88_increment():
    d = data(88)
    d["projects"] = [dict(d["projects"][0], id=str(i)) for i in range(30)]
    original = deepcopy(d)
    r = run(88, d)
    assert len(r["ready"]) == 30 and d == original


def test_88_negative():
    d = data(88)
    d["projects"].append(
        dict(d["projects"][0], id="B", dependencies=["lib@" + "b" * 64])
    )
    assert run(88, d)["ready"] == []


def test_88_rollback():
    d = data(88)
    d["projects"][0]["target"]["private"] = "NEVER_EXPORT"
    r = run(88, d)
    assert "NEVER_EXPORT" not in str(r) and r["ready"][0]["restore"]["schema"] == 1


def test_89_increment():
    for i in range(3):
        d = data(89)
        d["permits"][0]["days"] = 1 + i
        r = run(89, d)
        assert r["recheck"] == {"主片": ["句一"]} and ["queue", "review", "export"][
            i
        ] in str(r["issues"])


def test_89_negative():
    for n in [-1, 366, False]:
        d = data(89)
        d["permits"][0]["days"] = n
        with pytest.raises(ValueError):
            run(89, d)


def test_89_rollback():
    d = data(89)
    d["permits"][0]["revoked"] = True
    assert run(89, d)["issues"]
    d["permits"][0]["revoked"] = False
    assert not run(89, d)["issues"]


def test_90_increment():
    d = data(90)
    a = d["tasks"][0]
    a["rule"]["choice"] = "B"
    d["tasks"] = [dict(a, id=str(i), domain=str(i % 4)) for i in range(200)]
    r = run(90, d)
    assert (
        not r["issues"] and r["wins"] == 200 and not r["promoted"] and not r["executed"]
    )


def test_90_negative():
    for field, v in [
        ("ms", 600),
        ("version", "x"),
        ("authorized", False),
        ("choice", "fake"),
    ]:
        d = data(90)
        d["tasks"][0]["jev"][field] = v
        assert "异常" in run(90, d)["issues"][0]


def test_90_rollback():
    d = data(90)
    d["tasks"][0]["jev"]["choice"] = None
    assert run(90, d)["metrics"]["jev"]["abstain"] == 1 and not run(90, d)["executed"]
