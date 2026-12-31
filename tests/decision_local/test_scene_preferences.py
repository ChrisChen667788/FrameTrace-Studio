import json

import pytest

from frametrace.advisor.router import scene_key, task_hash
from frametrace.decision_local.events import corrections, workspace
from frametrace.store import Store

TASK = "请核查分组规则"
SCENE = {"user": "operator-A", "stage": "draft-review", "evidence": "record-A"}
CHOICE = {
    "action": "prefer",
    "id": "first",
    "tasks": ["review"],
    "task": TASK,
    "before": None,
    "after": "power_compare",
    "scene": SCENE,
}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_ADVISOR_EMBED", "0")
    store = Store(tmp_path, build_samples=False)
    try:
        yield store, store.listing()[0]["pid"]
    finally:
        store.close()


def plan(store, pid, scene=SCENE, task=TASK):
    body = {"task": task, "demo": True}
    if scene is not None:
        body["scene"] = scene
    return workspace("plan", store.root, pid, 1, body)


def undo(target):
    return {"action": "undo", "id": "undo-" + target, "target": target}


def test_preference_keeps_original_ranking_and_hides_scene(project):
    store, pid = project
    bank = store.listing()[1]["pid"]
    base = plan(store, pid)
    assert base["status"] == "ask" and base["options"]
    preview = corrections(store, pid, 1, {"events": [CHOICE], "preview": True})
    assert not preview["applied"] and not corrections(store, pid, 1, {})["events"]
    assert plan(store, pid)["status"] == "ask"
    receipt = corrections(store, pid, 1, {"events": [CHOICE]})
    assert receipt["events"] == preview["events"]
    assert receipt["events"][0]["scene"] == scene_key(SCENE)
    state = workspace("preferences", store.root, pid, 1, {})
    assert not state["prefer"] and state["active"][0]["scene"] == scene_key(SCENE)
    with store.tx() as db:
        for table, field in (("correction", "payload"), ("advisor_pref", "body")):
            raw = db.execute(
                f"select {field} from {table} where pid=?", (pid,)
            ).fetchone()[0]
            assert json.loads(raw)["key"] == task_hash(TASK)
            assert all(text not in raw for text in (TASK, *SCENE.values()))
    chosen = plan(store, pid)
    assert chosen["steps"][0]["id"] == CHOICE["after"]
    assert chosen["options"] == base["options"]
    assert plan(store, pid, task=TASK + "明细")["status"] == "ask"
    assert plan(store, pid, None)["status"] == "ask"
    assert plan(store, bank)["status"] == "ask"
    corrections(store, bank, 1, {"events": [dict(CHOICE, after="bank_rules")]})
    corrections(store, pid, 1, {"events": [undo("first")]})
    assert plan(store, pid)["status"] == "ask"
    assert plan(store, bank)["steps"][0]["id"] == "bank_rules"


@pytest.mark.parametrize("axis", SCENE)
def test_current_and_undo_are_local_to_the_same_scene(project, axis):
    store, pid = project
    other = {**SCENE, axis: "alternative"}
    alternate = dict(CHOICE, id="other", scene=other, after="power_patch")
    updated = dict(CHOICE, id="later", before=CHOICE["after"], after="power_balance")
    corrections(store, pid, 1, {"events": [CHOICE]})
    assert plan(store, pid, other)["status"] == "ask"
    with pytest.raises(ValueError, match="原值"):
        corrections(
            store, pid, 1, {"events": [dict(alternate, before=CHOICE["after"])]}
        )
    corrections(store, pid, 1, {"events": [alternate, updated]})
    with pytest.raises(ValueError, match="后续纠偏"):
        corrections(store, pid, 1, {"events": [undo("first")]})
    assert plan(store, pid, other)["steps"][0]["id"] == alternate["after"]
    corrections(store, pid, 1, {"events": [undo("other")]})
    assert plan(store, pid, other)["status"] == "ask"
    assert plan(store, pid)["steps"][0]["id"] == updated["after"]
    corrections(store, pid, 1, {"events": [undo("later")]})
    assert plan(store, pid)["steps"][0]["id"] == CHOICE["after"]


def test_legacy_preference_and_scoped_preference_are_independent(project):
    store, pid = project
    legacy = dict(CHOICE, id="legacy", after="bank_rules")
    del legacy["scene"]
    corrections(store, pid, 1, {"events": [legacy, CHOICE]})
    assert plan(store, pid, None)["steps"][0]["id"] == legacy["after"]
    assert plan(store, pid)["steps"][0]["id"] == CHOICE["after"]
    corrections(store, pid, 1, {"events": [undo("legacy")]})
    assert plan(store, pid, None)["status"] == "ask"
    assert plan(store, pid)["steps"][0]["id"] == CHOICE["after"]


@pytest.mark.parametrize("scene", [None, {}, "raw", dict(SCENE, user=" ")])
def test_incomplete_scene_rolls_back_batch(project, scene):
    store, pid = project
    bad = dict(CHOICE, id="bad", scene=scene)
    with pytest.raises(ValueError):
        corrections(store, pid, 1, {"events": [CHOICE, bad]})
    state = corrections(store, pid, 1, {})
    assert state["epoch"] == 0 and state["events"] == []
