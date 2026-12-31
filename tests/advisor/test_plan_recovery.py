"""No external materials. The initial overlong plan must remain inert."""

from frametrace.advisor.router import decide

from .test_integration import examples, execute, history, post

ACTIONS = [
    "plant_winding",
    "plant_section",
    "plant_slurry",
    "plant_drive",
    "plant_screen",
    "plant_circuit",
    "plant_sampling",
    "plant_trace",
]
# The seventh clause is a repeat. Splitting at the raw seventh clause is wrong.
TASK = "然后".join([*ACTIONS[:6], ACTIONS[0], *ACTIONS[6:]])


def test_work_orders_recover_all_distinct_actions_in_order(client, pid):
    body = {"task": TASK, "demo": True}
    first = post(client, pid, "plan", body)
    assert first["status"] == "ask" and "第 7 段" not in first["reason"]
    assert first["suggested_batches"] == [ACTIONS[:6], ACTIONS[6:]]
    execute(client, pid, body, first, 422)
    assert history(client, pid) == []
    material = examples(client, *ACTIONS)
    assert (
        post(client, pid, "plan", {"task": TASK, "inputs": material})["status"] == "ask"
    )
    # A draft with all its material must also be able to reach clarification.
    source = "进料为 50 kg/s。"
    brief = (
        client.post(
            f"/api/director/{pid}/1/brief", json={"task": TASK, "source": source}
        )
        .raise_for_status()
        .json()
    )
    assert brief["state"] == "clarify" and not brief["units"] and not brief["sent"]
    assert brief["suggested_batches"] == first["suggested_batches"]
    assert history(client, pid) == []
    restored = []
    for subset in first["suggested_batches"]:
        part = {**body, "manual": subset}
        plan = post(client, pid, "plan", part)
        assert plan["status"] == "matched" and "suggested_batches" not in plan
        result = execute(client, pid, part, plan)["result"]["data"]
        assert result["demo"]
        assert all(step["status"] == "ok" for step in result["steps"])
        restored.extend(s["id"] for s in result["steps"])
    assert restored == ACTIONS and len(history(client, pid)) == 2


def test_batch_hints_never_revive_exclusions_or_discard_missing_steps():
    blocked = decide(TASK + "然后自动下单")
    assert blocked["status"] == "blocked" and "suggested_batches" not in blocked
    for row in [
        decide(TASK, prefs={"disabled": [ACTIONS[0]]}),
        decide(TASK + "然后不要plant_trace"),
        decide(TASK + "然后优化一下"),
    ]:
        assert row["status"] == "ask"
        assert "suggested_batches" not in row


def test_work_order_split_preserves_reference_validation(client, pid):
    wrong = {ACTIONS[6]: {"x": {"$from": ACTIONS[7]}}}
    post(client, pid, "plan", {"task": TASK, "inputs": wrong}, 422)
    cross = {ACTIONS[6]: {"x": {"$from": ACTIONS[0]}}}
    plan = post(client, pid, "plan", {"task": TASK, "inputs": cross})
    assert plan["status"] == "ask" and "跨单" in plan["reason"]
    post(
        client, pid, "plan", {"task": TASK, "manual": ACTIONS[6:], "inputs": cross}, 422
    )
    assert not history(client, pid)
