"""Local pre-submit, loss-of-receipt, and offline distribution evidence."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

from frametrace.enterprise8 import ark
from frametrace.enterprise8.runner import Directory
from frametrace.production import fingerprint
from frametrace.projects import sample
from frametrace.studio_ops import v102, x502
from tools.offline_kit import locked


def test_T162_submission_scope_snapshot(tmp_path):
    pid = "c" * 32
    with closing(sqlite3.connect(tmp_path / "workspace.sqlite")) as db, db:
        db.execute("CREATE TABLE revision(pid TEXT,v INT,body TEXT)")
        db.execute(
            "INSERT INTO revision VALUES (?,1,?)",
            (pid, sample("flange").model_dump_json()),
        )
    store = Directory(tmp_path)
    ctx = SimpleNamespace(pid=pid, v=1, store=store, out=tmp_path)
    kinds = ["图纸", "掩码", "原文", "链接", "声音", "图片", "视频"]
    materials = [{"kind": k, "sha": fingerprint(k)} for k in kinds]
    with store.tx() as db:
        db.execute("CREATE TABLE ft8_limit(pid TEXT PRIMARY KEY,cap INT,slots INT)")
        db.execute("INSERT INTO ft8_limit VALUES (?,500,2)", (pid,))
        db.execute(
            "CREATE TABLE ft8_cost(pid TEXT,rev INT,bid TEXT,state TEXT,held INT,paid INT,receipt TEXT,PRIMARY KEY(pid,bid),UNIQUE(pid,receipt))"
        )
        db.execute("INSERT INTO ft8_cost VALUES (?,1,'P1','预占',113,0,null)", (pid,))
        v102.prepare(db)
        for i, item in enumerate(materials):
            db.execute(
                "INSERT INTO rights_log(sha,scope,until,proof,pid) VALUES(?,?,'2099-01-01','fixture',?)",
                (item["sha"], "允许展示" if i % 2 else "撤回", pid),
            )
    request = {
        "order": "P1",
        "authorization": "sample",
        "title": "边界",
        "prompt": "脱敏文本",
        "materials": materials,
    }
    result = x502.run(ctx, request)
    relevant = json.loads((tmp_path / "preview.json").read_text())
    preview = relevant["preview"]
    assert (
        not preview["live"]
        and preview["supplier_balance"] is preview["wait_seconds"] is None
    )
    assert (
        preview["held"],
        preview["remaining"],
        preview["concurrent"],
        preview["slots"],
    ) == (113, 387, 1, 2)
    assert "不会取消委托或退款" in preview["cancellation"]
    assert all(row["结论"] == "禁止附带外发" for row in result["rows"][1:])
    assert {row["类型"] for row in result["rows"][1:]} == set(kinds)
    assert {row["许可"] for row in result["rows"][1:]} == {"已撤回", "允许展示"}
    with store.tx() as db:
        assert not db.execute("SELECT * FROM ack").fetchall()
        assert not db.execute("SELECT * FROM bridge86").fetchall()
        db.execute("UPDATE ft8_limit SET cap=480")
    again = x502.run(ctx, request)
    assert result["data"]["approval"] != again["data"]["approval"]
    assert (
        json.loads((tmp_path / "preview.json").read_text())["preview"]["remaining"]
        == 367
    )


def test_T163_two_losses_one_order(tmp_path):
    """Loss on create and submit, process-reopen between both. No HTTP transport."""
    path = tmp_path / "order.sqlite"
    order = "L-200"
    plan = ark.plan(order, "本地", "仅本地演练", 2)
    posts = []
    remote = {"id": "S2", **plan["create"]}
    accepted = plan["submit"]["events"][0]

    def lose(method, path_part, body):
        assert method == "POST"
        with closing(sqlite3.connect(path)) as snapshot:
            row = snapshot.execute(
                "SELECT order_id,hold,digest,state FROM ack"
            ).fetchone()
            assert row == (
                order,
                97,
                fingerprint(plan),
                "create_unknown" if not posts else "submit_unknown",
            )
            assert snapshot.execute(
                "SELECT turn,client_event FROM ark_intent"
            ).fetchone() == (2, accepted["id"])
        posts.append((path_part, body))
        raise TimeoutError

    def send(db):
        return ark.transact(db, order, plan, 97, 120, lose, round_no=2)

    with closing(sqlite3.connect(path)) as db, pytest.raises(TimeoutError):
        send(db)
    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(ValueError):
            send(db)
        for choices in ([], [remote, remote | {"id": "S3"}]):

            def lookup(method, path_part, items=choices):
                assert method == "GET"
                return {"data": items}

            with pytest.raises(ValueError):
                ark.recover(db, order, lookup)
        assert ark.recover(db, order, lambda *_: {"data": [remote]})[0] == "created"
        with pytest.raises(TimeoutError):
            send(db)
    with closing(sqlite3.connect(path)) as db:
        with pytest.raises(ValueError):
            send(db)
        with pytest.raises(ValueError):
            ark.recover(db, order, lambda *_: {"data": [accepted | {"content": []}]})

        def lookup_event(method, path_part):
            assert method == "GET" and "types=user.message" in path_part
            return {"data": [accepted, accepted]}

        assert ark.recover(db, order, lookup_event)[0] == "accepted"
        assert send(db)[0] == "accepted"
        assert db.execute("SELECT COUNT(*),SUM(hold) FROM ack").fetchone() == (1, 97)
        assert db.execute(
            "SELECT COUNT(*) FROM ark_trace WHERE stage='accepted'"
        ).fetchone() == (1,)
    assert posts == [
        ("/sessions", plan["create"]),
        ("/sessions/S2/events", plan["submit"]),
    ]


def _inventory(root):
    dependencies = locked(root / "uv.lock")
    notice = (root / "THIRD_PARTY.txt").read_bytes()
    restricted = {
        "fonts": {".ttf", ".ttc", ".otf", ".woff", ".woff2"},
        "profiles": {".icc", ".icm", ".ocio", ".cube"},
        "weights": {".pt", ".safetensors", ".onnx", ".ckpt", ".gguf"},
        "media_tools": {".exe", ".dylib", ".so", ".dll"},
    }
    records = []
    for folder in ("frametrace", "client/release"):
        for file in (root / folder).rglob("*"):
            if not file.is_file():
                continue
            for kind, suffixes in restricted.items():
                if (
                    file.name.casefold() in ("ffmpeg", "ffprobe", "blender")
                    and kind == "media_tools"
                    or file.suffix.casefold() in suffixes
                ):
                    records.append((kind, file.relative_to(root).as_posix()))
    return {
        "runtime": {k: v["version"] for k, v in dependencies.items()},
        "notice": hashlib.sha256(notice).hexdigest(),
        "restricted": sorted(records),
    }


def test_T187_runtime_notice_and_restricted_assets(tmp_path):
    root = Path(__file__).resolve().parents[2]
    snapshot = _inventory(root)
    assert snapshot["runtime"]["pillow"] and snapshot["runtime"]["pypdf"]
    assert "three " in (root / "THIRD_PARTY.txt").read_text()
    for item in ("uv.lock", "THIRD_PARTY.txt"):
        (tmp_path / item).write_bytes((root / item).read_bytes())
    payload = tmp_path / "frametrace"
    payload.mkdir()
    assert not _inventory(tmp_path)["restricted"]
    for filename in ("font.TTC", "display.ICC", "model.safetensors", "ffmpeg"):
        (payload / filename).write_bytes(b"fixture only")
    current = _inventory(tmp_path)
    assert {kind for kind, _ in current["restricted"]} == {
        "fonts",
        "profiles",
        "weights",
        "media_tools",
    }
    assert (
        current["runtime"] == snapshot["runtime"]
        and current["notice"] == snapshot["notice"]
    )
    assert not snapshot["restricted"], "新增受限资源，请先核对再分发许可"
