"""Real local actions, no vendor requests or independent signoff."""

import json
from time import time
from types import SimpleNamespace

import pytest

from frametrace.advisor import policy
from frametrace.advisor.evidence import pricing
from frametrace.art_review.bridge import estimate
from frametrace.art_review.scene import PROVIDERS

from .test_integration import edit, execute, history, post, preferences

A = "plant_winding"
B = "plant_section"
TASK = "检查三角网格绕序设备剖面"
SCENE = {"user": "qa7", "stage": "model", "evidence": "mesh"}


def mesh():
    return {
        "points_mm": [[0, 0, 0], [12, 0, 0], [0, 17, 0], [0, 0, 20]],
        "triangles": [[0, 1, 2], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
    }


def price(epoch=0, a=430, b=89, cap=200):
    return {
        "task": TASK,
        "op": "quote",
        "epoch": epoch,
        "sheet": {
            "ref": "Q-502",
            "currency": "CNY",
            "cap": cap,
            "spent": 6,
            "expires": int(time()) + 900,
            "items": [
                {"id": A, "unit": a, "quantity": 1},
                {"id": B, "unit": b, "quantity": 2},
            ],
        },
    }


def flag(key, reason):
    return {"op": "avoid", "id": key, "task": TASK, "reason": reason}


def test_ambiguous_budget_replan_undo(client, pid):
    order = {"task": TASK, "demo": True}
    assert post(client, pid, "plan", order)["status"] == "ask"
    trial = post(client, pid, "evidence", dict(price(), preview=True))
    assert not trial["dispatched"] and trial["rules"]["epoch"] == 0
    assert not preferences(client, pid)["active"]
    event = post(client, pid, "evidence", price())
    assert TASK not in json.dumps(event, ensure_ascii=False)
    assert not event["independent_acceptance"]
    post(client, pid, "evidence", price(), 409)
    plan = post(client, pid, "plan", order)
    assert plan["status"] == "matched" and plan["steps"][0]["id"] == B
    d = plan["decision"]
    assert A in d["before"] and A not in d["after"] and d["total"] == 178
    assert post(client, pid, "plan", dict(order, scene=SCENE))["status"] == "ask"
    manual = dict(order, manual=[A])
    locked = post(client, pid, "plan", manual)
    assert locked["status"] == "blocked" and locked["steps"][0]["id"] == A
    execute(client, pid, manual, locked, 422)
    assert not history(client, pid)
    edit(client, pid, 1, [{"op": "undo", "ref": 1}])
    execute(client, pid, order, plan, 409)
    assert post(client, pid, "plan", order)["status"] == "ask"


def test_combined_bill_and_expiry(client, pid, monkeypatch):
    entry = price(a=18)
    post(client, pid, "evidence", entry)
    order = {"task": TASK, "manual": [A, B], "demo": True}
    plan = post(client, pid, "plan", order)
    assert plan["status"] == "blocked" and "整单" in plan["reason"]
    assert plan["decision"]["total"] == 196
    entry = price(1, a=16)
    post(client, pid, "evidence", entry)
    ok = post(client, pid, "plan", order)
    assert ok["status"] == "matched"
    monkeypatch.setattr(policy, "time", lambda: entry["sheet"]["expires"])
    execute(client, pid, order, ok, 409)
    blocked = post(client, pid, "plan", order)
    assert blocked["status"] == "blocked" and "过期" in blocked["reason"]
    assert not history(client, pid)


def test_material_recheck_and_feedback_order(client, pid):
    order = {"task": TASK, "manual": [A], "inputs": {A: mesh()}, "scene": SCENE}

    def report(ep=0):
        return {
            "op": "qc",
            "epoch": ep,
            "task": TASK,
            "id": A,
            "input": mesh(),
            "scene": SCENE,
        }

    def status():
        return post(client, pid, "plan", order)["status"]

    edit(client, pid, 0, [dict(flag(A, "quality"), scene=SCENE)])
    assert status() == "blocked"
    bad = report(1)
    bad["input"]["triangles"].pop()
    failed = post(client, pid, "evidence", bad)["evidence"]
    assert failed["outcome"] in ("invalid", "review")
    assert status() == "blocked"
    post(client, pid, "evidence", dict(report(2), input={"x": {"$from": B}}), 422)
    trial = post(client, pid, "evidence", dict(report(2), preview=True))
    assert trial["evidence"]["outcome"] == "ok" and status() == "blocked"
    proof = post(client, pid, "evidence", report(2))["evidence"]
    assert "points_mm" not in json.dumps(proof)
    assert status() == "matched"
    demo = dict(order, inputs={}, demo=True)
    assert post(client, pid, "plan", demo)["status"] == "blocked"
    order["inputs"][A]["points_mm"][1][0] += 1
    assert status() == "blocked"
    order["inputs"][A] = mesh()
    run = execute(client, pid, order)["result"]["data"]
    assert run["decision"]["checks"][A]["proof"] == proof["proof"]
    assert run["decision"]["recovered"] == [1] and not run["approved"]
    edit(client, pid, 3, [dict(flag(A, "quality"), scene=SCENE)])
    assert status() == "blocked"
    post(client, pid, "evidence", dict(price(4, a=8), scene=SCENE))
    assert status() == "blocked"
    edit(client, pid, 5, [dict(flag(A, "permission"), scene=SCENE)])
    post(client, pid, "evidence", report(6), 422)
    assert "权限" in post(client, pid, "plan", order)["reason"]


def test_reprice_after_budget_and_missing(client, pid):
    order = {"task": TASK, "demo": True, "manual": [A]}
    post(client, pid, "evidence", price(a=7))
    edit(client, pid, 1, [flag(A, "budget")])
    assert post(client, pid, "plan", order)["status"] == "blocked"
    partial = price(2)
    partial["sheet"]["items"].pop(0)
    post(client, pid, "evidence", partial)
    assert "缺少" in post(client, pid, "plan", order)["reason"]
    post(client, pid, "evidence", price(3, a=9))
    assert post(client, pid, "plan", order)["status"] == "matched"


@pytest.mark.parametrize(
    "field,value",
    [
        ("cap", True),
        ("spent", -1),
        ("currency", "USD"),
        ("expires", 0),
        ("items", []),
        ("ref", "bad reference"),
    ],
)
def test_reject_bad_sheet(client, pid, field, value):
    entry = price()
    entry["sheet"][field] = value
    post(client, pid, "evidence", entry, 422)
    assert preferences(client, pid)["epoch"] == 0


def test_real_estimate_shape_and_integrity(tmp_path):
    scene = SimpleNamespace(contract="f" * 64, brief={"referenceSha256": None})
    config = {
        k: {"model": k, "revision": "r1", "maxCents": i}
        for i, k in enumerate(PROVIDERS, 1)
    }
    sheet = price()["sheet"]
    art = estimate(tmp_path, scene, config)
    sheet["items"] = [{"id": A, "quantity": 2, "art": art}]
    costs = pricing(sheet, int(time()))["costs"][A]
    assert costs["total"] == 12 and set(costs["art"]["rates"]) == set(PROVIDERS)
    for change in [
        {"planId": 2},
        {"ready": False},
        {"maxCents": 1},
        {"providers": art["providers"][:-1]},
        {"providers": art["providers"][:1] * 3},
    ]:
        sheet["items"][0]["art"] = dict(art, **change)
        with pytest.raises(ValueError):
            pricing(sheet, int(time()))


def test_denied_material_cannot_be_checked(client, pid):
    from .test_integration import examples

    material = examples(client, "plant_photos")["plant_photos"]
    sha = material["photos"][0]["sha256"]
    client.post(
        f"/api/studio/{pid}/1/run/v102",
        json={"hash": sha, "action": "撤回", "proof": "撤回合成案例素材"},
    ).raise_for_status()
    post(
        client,
        pid,
        "evidence",
        {
            "task": "现场照片去重",
            "op": "qc",
            "epoch": 0,
            "id": "plant_photos",
            "input": material,
        },
        422,
    )
    assert not preferences(client, pid)["active"]


def test_policy_change_while_checking(client, pid, monkeypatch):
    from frametrace.advisor import runner

    previous = runner.batch

    def concurrent(*args):
        edit(client, pid, 0, [flag(A, "permission")])
        return previous(*args)

    monkeypatch.setattr(runner, "batch", concurrent)
    post(
        client,
        pid,
        "evidence",
        {"task": TASK, "op": "qc", "epoch": 0, "id": A, "input": mesh()},
        409,
    )
    assert preferences(client, pid)["epoch"] == 1


def test_offline_cli_roundtrip(tmp_path, capsys):
    from frametrace.advisor.record import main
    from frametrace.store import Store

    local = Store(tmp_path, build_samples=False)
    with local.tx() as db:
        pid = db.execute("select pid from revision where v=1 limit 1").fetchone()[0]
    local.close()
    spec = tmp_path / "price.json"
    args = [
        "--workspace",
        str(tmp_path),
        "--project",
        pid,
        "--revision",
        "1",
        "--input",
        str(spec),
    ]
    spec.write_text(json.dumps(price()))
    assert main([*args, "--preview"]) == 0
    assert json.loads(capsys.readouterr().out)["epoch"] == 0
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["epoch"] == 1
    assert main(args) == 2
    spec.write_text('{"task":"one","task":"two"}')
    assert main(args) == 2


@pytest.mark.parametrize("reason", ["style", "wrong"])
def test_preferences_never_waive_style_or_misselection(client, pid, reason):
    order = {"task": TASK, "manual": [A], "inputs": {A: mesh()}, "scene": SCENE}
    edit(
        client,
        pid,
        0,
        [
            dict(flag(A, reason), scene=SCENE),
            {"op": "prefer", "id": A, "task": TASK, "scene": SCENE},
        ],
    )
    post(client, pid, "evidence", dict(price(2, a=5), scene=SCENE))
    post(
        client,
        pid,
        "evidence",
        {
            "task": TASK,
            "op": "qc",
            "epoch": 3,
            "id": A,
            "input": mesh(),
            "scene": SCENE,
        },
    )
    result = post(client, pid, "plan", order)
    assert result["status"] == "blocked" and result["decision"]["recovered"] == []
    assert result["decision"]["selected"] == [A]
    assert result["decision"]["feedback"][0]["reason"] == reason
    assert (
        post(client, pid, "plan", {**order, "scene": dict(SCENE, user="qa8")})["status"]
        == "matched"
    )
    assert not history(client, pid)
