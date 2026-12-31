"""Join actual SQLite reviews to explicitly scoped feedback; no paid requests."""

import sqlite3

import pytest

from frametrace.art_review.bridge import estimate
from frametrace.art_review.scene import Scene
from frametrace.decision_local.events import workspace
from tests.art_review.test_panel import desk, grades, host, reveal, scene  # noqa: F401

from .test_evidence import SCENE, TASK, A, B, price
from .test_integration import edit, post, preferences


def evidence(d, **kw):
    return {
        "op": "style",
        "batch": d.batch,
        "epoch": 1,
        "scene": SCENE,
        "task": TASK,
        "id": A,
        "rejected": "A",
        **kw,
    }


def offer(d, cap=0, revision="private-id"):
    original = Scene.parse({**scene(), "task": revision})
    art = estimate(
        d.folder,
        original,
        {
            k: {"maxCents": cap, "model": k, "revision": "test-r"}
            for k in ("codex", "seedream", "minimax")
        },
    )
    body = price()
    body["scene"] = SCENE
    body["sheet"]["items"] = [
        {"id": A, "art": art, "quantity": 1},
        {"id": B, "unit": 5, "quantity": 1},
    ]
    return post(d.request, d.pid, "evidence", body)


def test_ballot_as_feedback_never_selects_a_provider_or_other_scope(desk):  # noqa: F811
    d = desk
    reveal(d, grades(), grades())
    offer(d)
    trial = post(d.request, d.pid, "evidence", evidence(d, preview=True))
    assert trial["rules"]["epoch"] == 1 and trial["evidence"]["panel"]["judges"] == 2
    assert not trial["evidence"]["panel"]["independent_acceptance"]
    for changed in (
        {"scene": None},
        {"rejected": "C"},
        {"batch": "0" * 32},
        {"id": B},
        {"input": {}},
        {"task": "另一个动作"},
    ):
        post(d.request, d.pid, "evidence", evidence(d, **changed), 422)
    assert preferences(d.request, d.pid)["epoch"] == 1
    result = post(d.request, d.pid, "evidence", evidence(d))
    assert result["evidence"]["reason"] == "style" and not result["dispatched"]
    post(d.request, d.pid, "evidence", evidence(d, epoch=2), 422)
    order = {"task": TASK, "scene": SCENE, "demo": True}
    outcome = post(d.request, d.pid, "plan", order)
    assert A in outcome["excluded"]
    assert outcome["decision"]["feedback"][0]["quote_n"] == 1
    assert not result["rules"]["disabled"]
    assert (
        A
        not in post(
            d.request, d.pid, "plan", {**order, "scene": {**SCENE, "user": "someone"}}
        )["excluded"]
    )
    with sqlite3.connect(d.db) as db:
        sha = db.execute("select checksum from candidates limit 1").fetchone()[0]
    d.request.post(
        f"/api/studio/{d.pid}/1/run/v102",
        json={"hash": sha, "action": "撤回", "proof": "withdraw after feedback"},
    ).raise_for_status()
    blocked = post(d.request, d.pid, "plan", order)
    assert blocked["status"] == "blocked" and "权限" in blocked["reason"]
    assert "panel" not in preferences(d.request, d.pid)["active"][-1]
    changed = edit(d.request, d.pid, 2, [{"op": "undo", "ref": 2}])
    assert changed["epoch"] == 3
    assert A not in post(d.request, d.pid, "plan", order)["excluded"]


@pytest.mark.parametrize("case", ["cap", "wrong-scene", "tie", "no-votes", "revoked"])
def test_art_panel_provenance(desk, case):  # noqa: F811
    d = desk
    if case != "no-votes":
        marks = grades(91, 91, 82) if case == "tie" else grades()
        reveal(d, marks, marks)
    offer(
        d, 1 if case == "cap" else 0, "other" if case == "wrong-scene" else "private-id"
    )
    if case == "revoked":
        with sqlite3.connect(d.db) as db:
            sha = db.execute("select checksum from candidates limit 1").fetchone()[0]
        d.request.post(
            f"/api/studio/{d.pid}/1/run/v102",
            json={"hash": sha, "action": "撤回", "proof": "withdraw fixture"},
        ).raise_for_status()
    post(d.request, d.pid, "evidence", evidence(d), 422)
    assert preferences(d.request, d.pid)["epoch"] == 1


def test_legacy_default_does_not_leak(client, pid):
    manual = {"op": "prefer", "id": "bank_rules", "task": TASK}
    edit(client, pid, 0, [manual])
    assert (
        post(client, pid, "plan", {"task": TASK, "demo": True})["steps"][0]["id"]
        == "bank_rules"
    )
    query = {"task": TASK, "demo": True, "scene": SCENE}
    assert post(client, pid, "plan", query)["status"] == "ask"


def test_offline_and_http_honor_revoked_indirect_input(client, pid):
    from frametrace.studio_ops.v102 import prepare

    photo, original = "a" * 64, "b" * 64
    with sqlite3.connect(client.workspace / "workspace.sqlite") as db:
        prepare(db)
        db.execute(
            "create table if not exists art_sources (pid text,asset text,source text,primary key(pid,asset,source))"
        )
        db.execute(
            "insert into art_sources(pid,asset,source) values(?,?,?)",
            (pid, photo, original),
        )
        db.execute(
            "insert into rights_log(sha,scope,pid) values(?,?,?)",
            (original, "撤回", pid),
        )
    body = {"task": "检查三角网格绕序", "inputs": {A: {"image": photo.upper()}}}
    for p in (
        workspace("plan", client.workspace, pid, 1, body),
        post(client, pid, "plan", body),
    ):
        assert p["status"] == "blocked" and not p["options"] and not p["token"]
    post(
        client,
        pid,
        "evidence",
        {"task": TASK, "epoch": 0, "id": A, "op": "qc", "input": body["inputs"][A]},
        422,
    )
