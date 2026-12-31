import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from frametrace.advisor import policy
from frametrace.app import create_app
from frametrace.decision_local.events import corrections, workspace
from frametrace.store import Store

SCENE = {"user": "demo", "stage": "render", "evidence": "diagram"}
TASK = "检查三角网格绕序设备剖面"
BODY = {"task": TASK, "demo": True, "scene": SCENE}
EDIT = {
    "action": "edit",
    "id": "rename",
    "field": "title",
    "tasks": ["cover"],
    "before": "连接法兰",
    "after": "新标题",
}
PREF = {
    "action": "prefer",
    "id": "choice",
    "tasks": ["screen"],
    "task": "请核查分组规则",
    "before": None,
    "after": "plant_screen",
}
UNDO = {"action": "undo", "id": "reset", "target": "rename"}


@pytest.fixture
def project(tmp_path):
    store = Store(tmp_path, build_samples=False)
    try:
        yield store, store.listing()[0]["pid"]
    finally:
        store.close()


def _run(store, pid, v, events, ok=True):
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "frametrace.decision_local",
            "events",
            "--workspace",
            str(store.root),
            "--project",
            pid,
            "--revision",
            str(v),
        ],
        text=True,
        check=False,
        input=json.dumps({"events": events}),
        capture_output=True,
        timeout=60,
    )
    assert result.returncode == (0 if ok else 2), result.stderr
    return json.loads(result.stdout) if ok else result.stderr


@pytest.mark.parametrize("reason", ["wrong", "style", "budget", "quality"])
def test_feedback_reorders_within_scene_only(project, reason):
    store, pid = project

    def plan(request=BODY, p=pid):
        return workspace("plan", store.root, p, 1, request)

    assert plan()["status"] == "ask"
    change = {
        "op": "avoid",
        "id": "plant_winding",
        "task": TASK,
        "scene": SCENE,
        "reason": reason,
    }
    result = workspace(
        "preferences", store.root, pid, 1, {"epoch": 0, "changes": [change]}
    )
    assert TASK not in json.dumps(result, ensure_ascii=False)
    assert not result["disabled"] and result["active"][0]["reason"] == reason
    chosen = plan()
    assert chosen["status"] == "matched" and chosen["steps"][0]["id"] == "plant_section"
    assert "#1" in chosen["exclusion_reasons"]["plant_winding"]
    assert "plant_winding" not in [r["id"] for r in chosen["options"]]
    for axis in SCENE:
        assert plan({**BODY, "scene": {**SCENE, axis: "other"}})["status"] == "ask"
    assert plan(p=store.listing()[1]["pid"])["status"] == "ask"
    assert plan({**BODY, "task": "检查三角网格绕序"})["status"] == "matched"
    workspace(
        "preferences",
        store.root,
        pid,
        1,
        {"epoch": 1, "changes": [{"op": "undo", "ref": 1}]},
    )
    assert plan()["status"] == "ask"


def test_permission_cannot_be_downgraded(project):
    store, pid = project
    with TestClient(create_app(store.root), headers={"x-frametrace": "local"}) as http:
        root = f"/api/advisor/{pid}/1"
        change = {"op": "avoid", "id": "plant_winding", "task": TASK, "scene": SCENE}

        def post(method, data):
            return http.post(root + "/" + method, json=data).raise_for_status().json()

        post(
            "preferences",
            {
                "epoch": 0,
                "changes": [
                    {**change, "reason": "permission"},
                    {**change, "reason": "style"},
                ],
            },
        )
        assert (
            post("plan", {**BODY, "manual": ["plant_section"]})["status"] == "blocked"
        )
        post("preferences", {"epoch": 2, "changes": [{"op": "undo", "ref": 1}]})
        assert post("plan", BODY)["status"] == "matched"
        post(
            "preferences",
            {
                "epoch": 3,
                "changes": [{**change, "reason": "budget", "id": "plant_section"}],
            },
        )
        assert post("plan", BODY)["status"] == "ask"
        assert post("events", {"events": [EDIT], "preview": True})["revision"] == 2
        assert store.read(pid)[0] == 1


def test_undo_process_boundary_and_order_guard(project):
    store, pid = project
    receipt = _run(store, pid, 1, [PREF, EDIT])
    assert receipt["revision"] == 2 and store.read(pid)[1].title == "新标题"
    assert (
        workspace("plan", store.root, pid, 2, {"task": PREF["task"], "demo": True})[
            "steps"
        ][0]["id"]
        == "plant_screen"
    )
    undo_prefer = {"action": "undo", "id": "back", "target": "choice"}
    simulated = corrections(
        store, pid, 2, {"events": [UNDO, undo_prefer], "preview": True}
    )
    assert store.read(pid)[0] == 2 and simulated["revision"] == 3
    result = _run(store, pid, 2, [UNDO, undo_prefer])
    assert result["impact"] == simulated["impact"]
    assert store.read(pid)[1] == store.read(pid, 1)[1]
    assert store.read(pid, 2)[1].title == "新标题"
    assert "重复" in _run(store, pid, 3, [dict(UNDO, id="new")], False)
    for state in ("inflight", "charged"):
        report = corrections(
            store,
            pid,
            3,
            {
                "events": [
                    {
                        "id": state,
                        "action": "order",
                        "before": None,
                        "after": state,
                        "tasks": ["one"],
                    }
                ]
            },
        )
        assert not report["refunded"] and not report["cancelled"]
        with pytest.raises(ValueError, match="订单"):
            corrections(
                store, pid, 3, {"events": [dict(UNDO, id="stop", target=state)]}
            )
    assert len(corrections(store, pid, 3, {})["events"]) == 6


def test_100_cross_process_preference_undo(project):
    store, pid = project
    changes = [dict(PREF, id=f"p{i}", task=f"任务{i}") for i in range(100)]
    undo = [dict(UNDO, id=f"u{i}", target=f"p{i}") for i in range(100)]
    assert _run(store, pid, 1, changes)["epoch"] == 100
    assert len(workspace("preferences", store.root, pid, 1, {})["prefer"]) == 100
    result = _run(store, pid, 1, undo)
    assert len(result["events"]) == 100 and result["epoch"] == 200
    assert not workspace("preferences", store.root, pid, 1, {})["prefer"]
    assert len(corrections(store, pid, 1, {})["events"]) == 200


def test_crash_before_commit_and_invalid_batch(project):
    store, pid = project
    script = """import sys,os,json
from frametrace.decision_local import events
def crash(*args):
    events.journal_original(*args)
    os._exit(23)
events.journal_original=events.journal
events.journal=crash
events.workspace("events",sys.argv[1],sys.argv[2],1,json.load(sys.stdin))"""
    proc = subprocess.run(
        [sys.executable, "-c", script, str(store.root), pid],
        input=json.dumps({"events": [EDIT, PREF]}),
        text=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 23
    assert store.read(pid)[0] == 1 and not corrections(store, pid, 1, {})["events"]
    with pytest.raises(ValueError):
        corrections(store, pid, 1, {"events": [PREF, EDIT, EDIT]})
    assert (
        store.read(pid)[0] == 1
        and not workspace("preferences", store.root, pid, 1, {})["active"]
    )


def test_expired_or_later_revision_is_not_rewritten(project, monkeypatch):
    store, pid = project
    monkeypatch.setattr(policy, "time", lambda: 1)
    corrections(store, pid, 1, {"events": [dict(PREF, days=1), EDIT]})
    monkeypatch.setattr(policy, "time", lambda: 86402)
    with pytest.raises(ValueError, match="有效"):
        corrections(store, pid, 2, {"events": [dict(UNDO, target="choice")]})
    new = store.read(pid)[1].model_copy(update={"title": "后续修订"})
    store.save(pid, 2, new, "测试")
    with pytest.raises(ValueError, match="后续修订"):
        corrections(store, pid, 3, {"events": [UNDO]})


def test_superseded_preference_cannot_return_a_false_restore(project):
    store, pid = project
    later = dict(PREF, id="later", before=PREF["after"], after="plant_section")
    corrections(store, pid, 1, {"events": [PREF, later]})
    with pytest.raises(ValueError, match="后续纠偏"):
        corrections(store, pid, 1, {"events": [dict(UNDO, target=PREF["id"])]})
    assert (
        workspace("plan", store.root, pid, 1, {"task": PREF["task"], "demo": True})[
            "steps"
        ][0]["id"]
        == "plant_section"
    )


@pytest.mark.parametrize("word", ["账号密码", "login", "ＰＵＢＬＩＳＨ"])
def test_restricted_alias_cannot_route(project, word):
    store, pid = project
    with pytest.raises(ValueError):
        workspace(
            "preferences",
            store.root,
            pid,
            1,
            {
                "epoch": 0,
                "changes": [{"op": "alias", "id": "plant_screen", "word": word}],
            },
        )
