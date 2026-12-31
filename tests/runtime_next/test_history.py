"""Targeted negative and recovery evidence. No credentials or real model jobs."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import closing
from types import SimpleNamespace

import pytest

from frametrace.enterprise8 import ark
from frametrace.pipeline_registry.adapters import ReadOnlyBroker
from frametrace.production import defaults
from frametrace.runtime_next import examples, run
from frametrace.runtime_next.privacy import reserve_once
from frametrace.studio_ops import n085, n094


def test_T161_paged_session_reread(tmp_path):
    body = ark.plan("ORDER1", "fixture", "offline", 2)
    assert body["create"]["tags"] == [{"key": "client_job_id", "value": "ORDER1"}]
    anchor = body["submit"]["events"][0]["id"]
    assert (
        anchor
        != ark.plan("ORDER1", "fixture", "offline", 3)["submit"]["events"][0]["id"]
    )

    def event(eid, t, kind="agent.message", **fields):
        return dict(
            id=eid,
            session_id="S1",
            type=kind,
            processed_at=f"2026-12-29T10:00:{t:02d}Z",
            **fields,
        )

    selected = event(anchor, 4, "user.message")
    stale = event("old", 1)
    current = event("current", 6)
    idle = event(
        "idle", 9, "session.status_idle", stop_reason={"type": "retries_exhausted"}
    )
    with closing(sqlite3.connect(tmp_path / "db")) as db:
        ark.journal(db)
        db.execute(
            "insert into ack values('ORDER1','digest',100,'accepted','S1',?)", (anchor,)
        )
        db.commit()
        assert not any(
            x["link"]
            for x in ark.history(
                db, "ORDER1", lambda *_: {"data": [current, selected, stale]}
            )
        )
    content = ["https://offline.invalid/movie.mp4"]
    calls = []

    def transport(method, path):
        assert method == "GET"
        calls.append(path)
        if "page=2" in path:
            return {"data": [selected, idle]}
        return {
            "data": [
                idle,
                event("old", 7, content=content),
                event("current", 8, content=content),
                event("tool", 5, "tool_call", content=content),
            ],
            "next_page": "2",
        }

    with closing(sqlite3.connect(tmp_path / "db")) as db:
        rows = ark.history(db, "ORDER1", transport)
        assert len(calls) == 2 and len(rows) == 5
        assert [x["eid"] for x in rows if x["has_candidate"]] == ["current"]
        assert [x["eid"] for x in rows if x["failed"]] == ["idle"]
        assert "offline.invalid" not in json.dumps(rows)
        assert db.execute("select hold from ack").fetchone() == (100,)
        with pytest.raises(ValueError):
            ark.history(db, "ORDER1", lambda *_: {"data": [], "next_page": "loop"})
        d = examples()[80]
        assert run(
            80, d | {"clocks": d["clocks"] | {"output_url": 85}, "action": "fetch"}
        )["issues"]


@pytest.mark.parametrize("director", ["Codex", "Claude"])
@pytest.mark.parametrize("mode", ["API", "交互", "导入", "本机"])
def test_T170_director_separate_from_access(tmp_path, director, mode):
    ctx = SimpleNamespace(out=tmp_path)
    d = defaults(n085.SPEC)
    route = d["routes"][0] | {"access": mode, "provider": "MiniMax 图像"}
    args = d | {
        "director": director,
        "scope": "仅本机",
        "task": "静帧",
        "routes": [route],
    }
    a = n085.run(ctx, args)["data"]
    assert not a["sent"] and bool(a["pick"]) == (mode == "导入")
    b = n085.run(ctx, args | {"scope": "允许脱敏外发"})["data"]
    assert not b["sent"] and bool(b["pick"]) == (mode != "本机")
    assert not n085.run(ctx, args | {"routes": [route | {"export": False}]})["data"][
        "pick"
    ]
    assert json.loads((tmp_path / "route.json").read_text())["director"] == director


def test_T179_one_use_and_local_fallback(tmp_path):
    alias = "fake-" + uuid.uuid4().hex
    stage = "voice"
    adapter = {
        "id": "offline",
        "version": "v1",
        "auth_ref": "placeholder",
        "address": "urn:local:offline",
    }
    broker = ReadOnlyBroker(
        {("pr", stage, "offline", "v1", "urn:local:offline", "placeholder"): alias}
    )
    args = {
        "project": "pr",
        "stage": stage,
        "adapter": adapter,
        "grant": "p1",
        "approved": True,
        "model_available": True,
        "remaining": 15,
        "price": 10,
    }
    with closing(sqlite3.connect(tmp_path / "trial.db")) as db:
        statuses = [reserve_once(db, broker, **args)]
        assert statuses[0]["route"] == "preview"
    with closing(sqlite3.connect(tmp_path / "trial.db")) as db:
        for i, change in enumerate(
            [
                {},
                {"model_available": False},
                {"approved": False},
                {"remaining": 9},
                {"project": "other"},
                {"stage": "research"},
                {"adapter": adapter | {"version": "v2"}},
            ]
        ):
            item = reserve_once(
                db, broker, **(args | {"grant": "p" + str(i + 1)} | change)
            )
            assert item["route"] == "local" and not item["dispatched"]
            statuses.append(item)
        assert (
            reserve_once(db, broker, **(args | {"enabled": False}))["route"] == "stop"
        )
        assert alias not in json.dumps(statuses)
        assert alias not in "".join(db.iterdump())
    assert alias.encode() not in (tmp_path / "trial.db").read_bytes()


def test_T189_plugin_version_and_recover(tmp_path, monkeypatch):
    d = defaults(n094.SPEC)
    new = {
        "action": "启用",
        "manifest": d["manifest"] | {"version": 2, "metrics": ["shots"]},
    }
    with closing(sqlite3.connect(tmp_path / "trial.db")) as db:
        db.row_factory = sqlite3.Row
        db.execute("create table revision(pid text,v integer)")
        db.execute("insert into revision values('p',1)")
        ctx = SimpleNamespace(
            out=tmp_path,
            pid="p",
            v=1,
            store=SimpleNamespace(tx=lambda: db),
            project=SimpleNamespace(shots=[1, 2], params={"fixture": "no export"}),
        )
        n094.run(ctx, d)
        with pytest.raises(ValueError):
            n094.run(ctx, new)
        with pytest.raises(ValueError):
            n094.run(ctx, new | {"manifest": new["manifest"] | {"metrics": ["other"]}})
        n094.run(ctx, d | {"action": "禁用"})
        with pytest.raises(ValueError):
            n094.run(ctx, d | {"action": "运行"})
        n094.run(ctx, new)
        with monkeypatch.context() as local:
            local.setattr(n094, "WORKER", "import time; time.sleep(4)")
            with pytest.raises(ValueError, match="扩展中断"):
                n094.run(ctx, new | {"action": "运行"})
        assert not (tmp_path / "statistics.json").exists()
        n094.run(ctx, new | {"action": "运行"})
        assert json.loads((tmp_path / "statistics.json").read_text()) == {"shots": 2}
        with pytest.raises(ValueError):
            n094.run(ctx, d | {"action": "运行"})
