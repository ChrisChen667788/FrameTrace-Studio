"""Legacy avoid and prefer rules have the same unscoped reach."""

from frametrace.advisor import semantic
from frametrace.decision_local.events import workspace

from .test_integration import edit, post

TASK = "请核查分组规则"
ORDER = {"task": TASK, "demo": True}
SCENE = {"user": "model-A", "stage": "review", "evidence": "table"}
PICK = {"task": TASK, "id": "plant_screen", "op": "prefer"}
AVOID = {**PICK, "op": "avoid"}


def test_scoped_preference_survives_legacy_avoid_and_undo(client, pid):
    edit(client, pid, 0, [PICK, AVOID, {**PICK, "scene": SCENE}])
    for body in (ORDER, {**ORDER, "scene": None}):
        assert post(client, pid, "plan", body)["status"] == "ask"
    scoped = {**ORDER, "scene": SCENE}
    selected = post(client, pid, "plan", scoped)
    assert selected["status"] == "matched"
    assert selected["steps"][0]["id"] == PICK["id"]
    assert PICK["id"] not in selected["exclusion_reasons"]
    offline = workspace("plan", client.workspace, pid, 1, scoped)
    assert offline["steps"] == selected["steps"]
    edit(client, pid, 3, [{"op": "undo", "ref": 2}])
    assert post(client, pid, "plan", ORDER)["steps"][0]["id"] == PICK["id"]
    assert post(client, pid, "plan", scoped)["steps"] == selected["steps"]


def test_semantic_filter_separates_legacy_and_scoped_feedback(client, pid, monkeypatch):
    monkeypatch.setenv("FT_ADVISOR_EMBED", "1")
    monkeypatch.setattr(
        semantic, "suggest", lambda _: [{"id": PICK["id"], "similarity": 0.99}]
    )

    def visible(**scope):
        result = post(client, pid, "plan", {**ORDER, **scope})
        assert result["status"] == "ask"
        return PICK["id"] in {option["id"] for option in result["options"]}

    assert visible()
    edit(client, pid, 0, [AVOID])
    assert not visible() and not visible(scene=None)
    assert visible(scene=SCENE)
    edit(client, pid, 1, [{**AVOID, "scene": SCENE, "reason": "style"}])
    assert not visible(scene=SCENE)
    for axis in SCENE:
        assert visible(scene={**SCENE, axis: "other"})
    edit(client, pid, 2, [{"op": "undo", "ref": 1}])
    assert visible() and not visible(scene=SCENE)
    edit(client, pid, 3, [{"op": "disable", "id": PICK["id"]}])
    assert not visible() and not visible(scene={**SCENE, "user": "other"})
