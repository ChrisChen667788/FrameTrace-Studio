"""Offline operation, failure and recovery. No paid or scheduled work."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from hashlib import sha256

import pytest
from PIL import Image

from frametrace.pipeline_registry.catalog import STEPS
from frametrace.pipeline_registry.guard import digest
from frametrace.runtime_next import examples, ledger, media, privacy, run


def case(n):
    return examples()[n]


def test_71_increment():
    a = case(71)
    b = a | {"domain": "power", "project": "B"}
    results = [run(71, p) for p in (a, b) * 25]
    assert results[0]["applied"] == {
        "cap": 60,
        "forbid": ["no_external"],
        "target": "studio",
        "style": "line",
    }
    assert results[0]["ignored"] == ["stage"]
    assert len({r["route"] for r in results}) == 2
    assert all(r == results[i % 2] for i, r in enumerate(results))


def test_71_negative():
    d = case(71)
    assert (
        run(71, d | {"domain": "new", "expected": run(71, d)["binding"]})["route"]
        is None
    )
    d["layers"]["shot"]["cap"] = True
    with pytest.raises(ValueError):
        run(71, d)


def test_71_rollback():
    d = case(71)
    orig = run(71, d)
    bound = d | {"expected": orig["binding"]}
    assert run(71, bound | {"revision": 2})["state"] == "blocked"
    assert orig == run(71, bound)


def test_72_increment():
    d = case(72)
    saved = run(72, d)
    previous = d | {"approval": saved["plan"], "cache": saved["cache"]}
    assert len(run(72, previous)["unchanged"]) == 2
    for change in [
        {"version": "r2"},
        {"price": 2},
        {"region": "west"},
        {"quote": "q2"},
    ]:
        amended = deepcopy(previous)
        amended["stages"][1].update(change)
        out = run(72, amended)
        assert out["state"] == "blocked" and out["unchanged"] == ["research"]


def test_72_negative():
    d = case(72)
    d["stages"].append(d["stages"][0])
    with pytest.raises(ValueError):
        run(72, d)


def test_72_rollback():
    d = case(72)
    d["approval"] = run(72, d)["plan"]
    assert run(72, d | {"material": "changed"})["issues"]
    assert run(72, d | {"workflow": "v2"})["issues"]
    assert not run(72, d)["issues"]


def test_73_increment():
    d = case(73) | {
        "count": 100,
        "pages": [
            {"page": i, "text": f"第{i}页", "referenced": i % 2 == 0}
            for i in range(100, 0, -1)
        ],
    }
    initial = run(73, d)
    assert [p["page"] for p in initial["mapping"]] == list(range(1, 101))
    d["receipts"] = [
        {"hash": p["hash"], "until": 110 if p["page"] != 66 else 90}
        for p in initial["mapping"]
    ]
    assert run(73, d)["resume"] == [66]
    d["pages"].pop(2)
    assert run(73, d)["missing"] == [98]
    d["pages"].append({"page": 98, "text": "第98页", "referenced": True})
    assert run(73, d)["resume"] == [66]


def test_73_negative():
    assert run(73, case(73) | {"pages": []})["missing"] == [1, 2]
    with pytest.raises(ValueError):
        run(73, case(73) | {"pages": [case(73)["pages"][0]] * 2})


def test_73_rollback():
    d = case(73)
    d["receipts"] = [{"hash": p["hash"], "until": 100} for p in run(73, d)["mapping"]]
    assert run(73, d | {"now": 100})["resume"] == [1, 2]
    assert run(73, d | {"mode": "local", "now": 100})["resume"] == []
    assert run(73, d)["resume"] == []


def test_74_increment(tmp_path):
    d = case(74)
    result = run(74, d)
    path = media.publish(tmp_path, d)
    assert sha256(path.read_bytes()).hexdigest() == result["sha256"]
    with Image.open(path) as image:
        assert image.size == (640, 360)
        image.verify()
    assert media.publish(tmp_path, d) == path


def test_74_negative(tmp_path):
    d = case(74)
    for broken in [
        {"codec": False},
        {"free": 12},
        {"mounted": False},
        {"attachment": d["attachment"] | {"pages": []}},
    ]:
        assert not run(74, d | broken)["artifacts"]
        with pytest.raises(ValueError):
            media.publish(tmp_path, d | broken)
    with pytest.raises(ValueError):
        run(74, d | {"volume": "../etc"})
    assert not list(tmp_path.iterdir())


def test_74_rollback(tmp_path):
    d = case(74)
    path = media.publish(tmp_path, d)
    before = path.read_bytes()
    moved = tmp_path.with_name(tmp_path.name + "_parked")
    tmp_path.rename(moved)
    try:
        with pytest.raises(FileNotFoundError):
            media.publish(tmp_path, d)
    finally:
        moved.rename(tmp_path)
    assert media.publish(tmp_path, d).read_bytes() == before
    path.write_bytes(b"retain")
    with pytest.raises(ValueError):
        media.publish(tmp_path, d)
    assert path.read_bytes() == b"retain"


def test_75_increment():
    d = case(75)
    d["stages"] = [d["stages"][0] | {"stage": k} for k in STEPS]
    a = run(75, d)
    b = run(75, d | {"stages": [row | {"adapter": "beta"} for row in d["stages"]]})
    assert len(set(a["checks"].values()) | set(b["checks"].values())) == 32
    d["stages"][0]["adapter"] = "beta"
    result = run(75, d | {"prior": a["checks"]})
    assert result["changed"] == ["route"]
    assert result["winner"] is None and not result["live_verified"]


def test_75_negative():
    d = case(75)
    d["approval"] = run(75, d)["plan"]
    for change in [
        {"version": "v2"},
        {"price": 5},
        {"input": "other"},
        {"licensed": False},
        {"consent": False},
    ]:
        changed = deepcopy(d)
        changed["quotes"]["seedream"].update(change)
        assert run(75, changed)["issues"]
    assert run(75, d | {"spent": 21})["issues"]
    assert run(75, d | {"attempt": 2})["issues"]
    d["quotes"].pop("minimax")
    with pytest.raises(ValueError):
        run(75, d)


def test_75_rollback():
    d = case(75)
    a = run(75, d)
    d["stages"][1]["enabled"] = False
    assert run(75, d)["state"] == "blocked"
    d["stages"][1]["enabled"] = True
    assert run(75, d) == a


def chain(n):
    a, b = case(76)["nodes"]
    a["id"] = "node0"
    nodes = [a]
    for i in range(1, n):
        step = deepcopy(b)
        step["id"] = f"node{i}"
        step["inputs"][0]["node"] = nodes[-1]["id"]
        nodes.append(step)
    return {"nodes": nodes}


def test_76_increment():
    d = chain(100)
    a = run(76, d)
    d["nodes"][50]["revision"] += 1
    b = run(76, d | {"cache": a["cache"]})
    assert len(b["reuse"]) == len(b["rebuild"]) == 50
    assert b["rebuild"][0] == "node50"


def test_76_negative():
    for change in [
        {"fps": 60},
        {"colour": "ACEScg"},
        {"mime": "image/png"},
        {"timecode": [0, 0, 2, 0]},
    ]:
        d = case(76)
        d["nodes"][1]["inputs"][0]["expected"].update(change)
        with pytest.raises(ValueError):
            run(76, d)
    with pytest.raises(ValueError):
        run(76, {"nodes": case(76)["nodes"][::-1]})


def test_76_rollback():
    d = case(76)
    original = run(76, d)
    d["nodes"][1]["inputs"][0]["field"] = ["tracks", 1]
    with pytest.raises(ValueError):
        run(76, d)
    d["nodes"][1]["inputs"][0]["field"] = ["tracks", 0]
    assert run(76, d) == original


def event(k, operation, i):
    return {"id": k, "op": operation, "event": "e" + str(i)}


def test_77_increment():
    j = case(77)["jobs"][0]
    start = datetime(2026, 10, 1, 12)
    jobs = [
        j
        | {
            "id": f"j{i}",
            "local": (start + timedelta(days=i)).strftime("%Y-%m-%d %H:%M"),
        }
        for i in range(100)
    ]
    events = [
        event(j["id"], op, f"{i}-{op}")
        for i, j in enumerate(jobs)
        for op in ("start", "done")
    ]
    out = run(77, {"jobs": jobs, "events": events * 2})
    assert out["events"] == 200 and not out["scheduled"]
    assert len({j["utc"] for j in out["jobs"].values() if j["status"] == "done"}) == 100
    a, b = run(77, case(77))["jobs"].values()
    assert a["utc"] != b["utc"]


def test_77_negative():
    d = case(77)
    d["events"][1]["op"] = "review"
    with pytest.raises(ValueError):
        run(77, d | {"events": d["events"] + [event("b", "start", 3)]})
    with pytest.raises(ValueError):
        run(77, d | {"events": [event("a", "cancel", 3), event("a", "start", 4)]})
    d["jobs"][0]["local"] = "2026-03-08 02:30"
    with pytest.raises(ValueError):
        run(77, d)


def test_77_rollback():
    d = case(77)
    d["jobs"].append(d["jobs"][0] | {"id": "c", "series": "power"})
    d["events"][1]["op"] = "fail"
    d["events"].extend([event("c", "start", 3), event("c", "done", 4)])
    out = run(77, d)
    assert out["held"] == ["a", "b"]
    assert out["jobs"]["c"]["status"] == "done"
    d["events"].extend(
        [event("a", op, i) for i, op in enumerate(("resume", "start", "done"), 5)]
    )
    assert run(77, d)["held"] == []


def test_78_increment(tmp_path):
    d = case(78)
    with closing(sqlite3.connect(tmp_path / "db")) as db:
        early = ledger.reconcile(db, d | {"events": d["events"][1:]})
        assert early["frozen"]
        late = ledger.reconcile(db, d | {"events": d["events"] * 2})
        assert late["unique"] == 4 and late["difference"] == 0 and not late["frozen"]
        assert ledger.reconcile(db, d) == late
    assert run(78, d | {"status": "failure"})["frozen"]


def test_78_negative():
    d = case(78)
    assert run(78, d | {"people": ["Alice", "ＡＬＩＣＥ"]})["frozen"]
    assert run(78, d | {"observed": None})["rebuild"]
    d["events"][0]["currency"] = "USD"
    with pytest.raises(ValueError):
        run(78, d)


def test_78_rollback():
    d = case(78)
    with closing(sqlite3.connect(":memory:")) as db:
        saved = ledger.reconcile(db, d)
        e = d["events"][0]
        with pytest.raises(ValueError):
            ledger.reconcile(
                db, d | {"events": [e | {"event": "extra"}, e | {"amount": 3}]}
            )
        with pytest.raises(ValueError):
            ledger.reconcile(db, d | {"round": 2})
        assert ledger.reconcile(db, d) == saved


def test_79_increment():
    d = case(79)
    contexts = [
        {
            "headers": ["SENSITIVE"],
            "url": "https://example.invalid/SENSITIVE",
            "recording": "SENSITIVE",
            "document": "SENSITIVE",
        }
        for _ in range(30)
    ]
    d["events"] = [
        d["events"][0] | {"context": c, "state": "timeout" if i == 7 else "ok"}
        for i, c in enumerate(contexts)
    ]
    for channel in ("debug", "metrics", "finance", "team"):
        out = run(79, d | {"channel": channel})
        assert "SENSITIVE" not in json.dumps(out)
        bad = [r for r in out["rows"] if r["state"] == "timeout"]
        assert len(bad) == 1
        if channel == "metrics":
            assert bad[0]["count"] == 1
        else:
            assert bad[0]["sequence"] == 8
            assert ("slot" in bad[0]) == (channel == "debug")
            assert ("cents" in bad[0]) == (channel == "finance")


def test_79_negative():
    d = case(79)
    d["events"][0]["context"] = {"Authorization": "demo"}
    with pytest.raises(ValueError) as exc:
        run(79, d)
    assert "demo" not in str(exc.value)


def test_79_rollback():
    d = case(79)
    out = run(79, d)
    with pytest.raises(ValueError):
        run(79, d | {"channel": "all"})
    assert run(79, d) == out


def test_80_increment():
    d = case(80)
    for clock in privacy.CLOCKS:
        for op, required in privacy.ACTIONS.items():
            result = run(
                80, d | {"clocks": d["clocks"] | {clock: d["commit"]}, "action": op}
            )
            assert bool(result["issues"]) == (clock in required)
            assert not result["precheck"]


def test_80_negative():
    d = case(80)
    old = run(80, d)["binding"]
    for patch in [
        {"revoked": True},
        {"revision": 4},
        {"prefs": "v2"},
        {"material": "replace"},
        {"project": "q"},
    ]:
        assert run(80, d | patch | {"expected": old})["issues"]


def test_80_rollback():
    d = case(80)
    old = run(80, d)["binding"]
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute("CREATE TABLE rt_review(binding TEXT PRIMARY KEY,proof TEXT)")
        db.execute("INSERT INTO rt_review VALUES ('previous','saved')")
        for stale in [
            {"prefs": "new"},
            {"revoked": True},
            {"revision": 4},
            {"material": "r2"},
            {},
        ]:
            times = iter((90, 100 if not stale else 95))
            current = iter((d, d | stale))
            with pytest.raises(ValueError, match="保存前"):
                privacy.save_preview(
                    db,
                    old,
                    lambda ctx, cur=current: next(cur),
                    lambda ts=times: next(ts),
                    lambda: "new",
                )
            assert db.execute("SELECT * FROM rt_review").fetchall() == [
                ("previous", "saved")
            ]
        privacy.save_preview(db, old, lambda ctx: d, lambda: 95, lambda: "good")
        assert db.execute(
            "SELECT proof FROM rt_review WHERE binding=?", (old,)
        ).fetchone() == (digest("good"),)


@pytest.mark.parametrize("n", range(71, 81))
def test_runtime_boundary(n):
    d = case(n)
    original = deepcopy(d)
    result = run(n, d)
    assert not result["dispatched"] and not result["independent_acceptance"]
    assert result["state"] == "review" and d == original
    with pytest.raises(ValueError):
        run(n, d | {"script_command": "do not execute"})


def test_rebinding_project_and_attachments():
    d = case(73)
    previous = run(73, d)
    d["receipts"] = [{"hash": p["hash"], "until": 121} for p in previous["mapping"]]
    assert run(73, d)["resume"] == []
    assert run(73, d | {"domain": "other"})["resume"] == [1, 2]
    image = case(74)
    image["expected"] = run(74, image)["binding"]
    assert run(74, image | {"samples": [1, 2]})["artifacts"] == []
    image["attachment"]["domain"] = "other"
    assert not run(74, image)["artifacts"]


def test_protocol_corruption_and_changed_art(monkeypatch):
    from frametrace.runtime_next import route

    d = case(75)
    previous = run(75, d)
    d["prior"] = previous["checks"]
    d["quotes"]["codex"]["price"] += 2
    assert run(75, d)["changed"] == ["still"]
    d["stages"][0]["adapter"] = "beta"
    monkeypatch.setattr(
        route,
        "_beta",
        lambda raw: b'{"host":"beta","formats":[],"id":"invalid","version":1}',
    )
    with pytest.raises(ValueError):
        run(75, d)
