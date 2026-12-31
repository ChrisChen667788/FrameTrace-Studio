"""Offline API tests with the real app, SQLite store, plans, ledger and files."""

import hashlib
import json
from copy import deepcopy

import pytest

from frametrace.advisor import policy

from .conftest import new_project


def post(http, pid, method, data, status=200, version=1):
    response = http.post(f"/api/advisor/{pid}/{version}/{method}", json=data)
    assert response.status_code == status, response.text[:500]
    return response.json()


def preferences(http, pid):
    return http.get(f"/api/advisor/{pid}/1/preferences").raise_for_status().json()


def edit(http, pid, epoch, changes, preview=False, status=200):
    return post(
        http,
        pid,
        "preferences",
        {"epoch": epoch, "changes": changes, "preview": preview},
        status,
    )


def execute(http, pid, body, plan=None, status=200):
    if plan is None:
        plan = post(http, pid, "plan", body)
        assert plan["status"] == "matched", plan
    return post(http, pid, "execute", {"token": plan["token"], "body": body}, status)


def history(http, pid):
    return http.get(f"/api/studio/{pid}/1/history?op=x602").raise_for_status().json()


def examples(http, *keys):
    catalog = http.get("/api/advisor/catalog").raise_for_status().json()
    data = {a["id"]: a["example"] for a in catalog["actions"] if a["id"] in keys}
    assert set(data) == set(keys)
    return data


def chained(http):
    material = examples(http, "plant_winding", "plant_section")
    material["plant_section"]["triangles"] = {
        "$from": "plant_winding",
        "path": ["triangles"],
    }
    return {"task": "查三角网格绕序，然后取设备剖面", "inputs": material}


def test_catalog_and_demo(client, pid):
    catalog = client.get("/api/advisor/catalog").raise_for_status().json()
    assert {a["domain"] for a in catalog["actions"]} == {
        "plant",
        "bank",
        "power",
        "film",
    }
    assert len(catalog["digest"]) == 64
    body = {"task": "不要调用 UE，检查三角网格绕序", "demo": True}
    p = post(client, pid, "plan", body)
    assert p["status"] == "matched" and p["context"]["catalog"] == catalog["digest"]
    assert p["steps"][0]["upstream"] and not p["steps"][0]["missing"]
    assert history(client, pid) == []
    row = execute(client, pid, body, p)
    detail = row["result"]["data"]
    assert detail["demo"] is True and not detail["approved"]
    assert detail["steps"][0]["status"] == "ok"
    assert row["inputs"].keys() == {"fingerprint"}
    assert body["task"] not in json.dumps(row, ensure_ascii=False)
    post(
        client, pid, "plan", {**body, "inputs": examples(client, "plant_winding")}, 422
    )

    for task, expected in [
        ("工业矿山检查滤扇跟踪、反吹卸饼和连续碰撞", ["plant_disc", "plant_clearance"]),
        (
            "检查电力购电需求，然后核对信用卡岗位权限，然后复核大模型训练曲线，然后查矿浆质量平衡",
            ["power_balance", "bank_rules", "film_checkpoints", "plant_slurry"],
        ),
    ]:
        steps = execute(client, pid, {"task": task, "demo": True})["result"]["data"][
            "steps"
        ]
        assert [(s["id"], s["status"]) for s in steps] == [(k, "ok") for k in expected]


def test_match_requires_material(client, pid):
    body = {"task": "核对矿浆质量平衡"}
    incomplete = post(client, pid, "plan", body)
    assert (
        incomplete["status"] == "needs_input"
        and "streams" in incomplete["steps"][0]["missing"]
    )
    execute(client, pid, body, incomplete, 422)
    post(
        client, pid, "plan", {**body, "inputs": examples(client, "plant_section")}, 422
    )
    for task, status in [("优化一下", "ask"), ("自动下单", "blocked")]:
        request = {"task": task, "demo": True}
        p = post(client, pid, "plan", request)
        assert p["status"] == status
        execute(client, pid, request, p, 422)
    assert history(client, pid) == []


def test_chain_history_and_receipt(client, pid):
    body = chained(client)
    plan = post(client, pid, "plan", body)
    assert [s["id"] for s in plan["steps"]] == ["plant_winding", "plant_section"]
    row = execute(client, pid, body, plan)
    data = row["result"]["data"]
    assert not data["demo"] and data["signature"] == plan["token"]
    first, last = data["steps"]
    assert first["status"] == last["status"] == "ok"
    assert first["output"]["reversed"] == [0]
    assert last["output"]["loops"][0]["perimeter_mm"] == pytest.approx(20.4852813742)
    assert [r["rid"] for r in history(client, pid)] == [row["rid"]]
    url = f"/api/studio/{pid}/1/runs/{row['rid']}"
    assert client.get(url).raise_for_status().json() == row
    artifact = client.get(url + "/advisor.json").raise_for_status()
    assert hashlib.sha256(artifact.content).hexdigest() == row["files"][0]["sha256"]
    assert artifact.json()["steps"] == data["steps"]
    other = new_project(client)
    assert client.get(url.replace(pid, other)).status_code == 404
    execute(client, other, body, plan, 409)
    assert not history(client, other)


def test_plan_references(client, pid):
    body = chained(client)
    for ref in [
        {"$from": "plant_section"},
        {"$from": "plant_scale"},
        {"$from": "plant_winding", "path": [-1]},
        {"$from": "plant_winding", "path": [True]},
        {"$from": "plant_winding", "path": "triangles"},
        {"$from": "plant_winding", "path": [0] * 17},
        {"$from": "plant_winding", "extra": 0},
    ]:
        body["inputs"]["plant_section"]["triangles"] = ref
        post(client, pid, "plan", body, 422)
    body = chained(client)
    body["inputs"]["plant_winding"]["triangles"] = {
        "$from": "plant_section",
        "path": ["loops"],
    }
    post(client, pid, "plan", body, 422)
    assert not history(client, pid)


def test_chain_invalid_and_stop(client, pid):
    body = chained(client)
    body["inputs"]["plant_section"]["triangles"]["path"] = ["absent"]
    steps = execute(client, pid, body)["result"]["data"]["steps"]
    assert [s["status"] for s in steps] == ["ok", "invalid"]
    assert "路径" in steps[-1]["note"]
    body = chained(client)
    body["inputs"]["plant_winding"]["triangles"][0] = [1, 1, 1]
    steps = execute(client, pid, body)["result"]["data"]["steps"]
    assert [s["status"] for s in steps] == ["invalid", "skipped"]
    wrong = examples(client, "plant_slurry", "plant_circuit")
    wrong["plant_slurry"]["streams"][2]["solids_pct"] = 30
    steps = execute(
        client, pid, {"task": "矿浆质量平衡，然后返料闭路", "inputs": wrong}
    )["result"]["data"]["steps"]
    assert [s["status"] for s in steps] == ["review", "skipped"]
    assert not steps[0]["output"]["ok"] and "output" not in steps[1]


def test_plan_receipt_staleness(client, pid):
    body = chained(client)
    old = post(client, pid, "plan", body)
    changed = deepcopy(body)
    changed["inputs"]["plant_section"]["offset_mm"] = 5
    execute(client, pid, changed, old, 409)
    edit(client, pid, 0, [{"op": "disable", "id": "plant_photos"}])
    execute(client, pid, body, old, 409)
    next_plan = post(client, pid, "plan", body)
    assert old["token"] != next_plan["token"]
    project = client.get(f"/api/p/{pid}").raise_for_status().json()["data"]
    project["title"] = "修订后的合成案例"
    revision = client.put(f"/api/p/{pid}/1", json=project).raise_for_status().json()
    assert revision["v"] == 2
    execute(client, pid, body, next_plan, 409)
    post(client, pid, "plan", body, 409)
    v2 = post(client, pid, "plan", body, version=2)
    assert v2["context"]["v"] == 2 and v2["token"] != next_plan["token"]
    assert not history(client, pid)


def test_preferences_isolation_and_migration(client, pid):
    target = new_project(client)
    task = {"task": "核验灰扇时窗", "demo": True}
    alias = {"op": "alias", "id": "plant_disc", "word": "灰扇时窗"}
    assert post(client, target, "plan", task)["status"] == "ask"
    source = edit(client, pid, 0, [alias, {"op": "disable", "id": "plant_screen"}])
    assert source["epoch"] == 2
    assert post(client, pid, "plan", task)["steps"][0]["id"] == "plant_disc"
    assert not preferences(client, target)["aliases"]
    transfer = [
        {k: v for k, v in x.items() if k in {"op", "id", "word"}}
        for x in source["active"]
    ]
    preview = edit(client, target, 0, transfer, preview=True)
    assert (
        preview["aliases"] == source["aliases"]
        and preview["disabled"] == source["disabled"]
    )
    assert preferences(client, target)["epoch"] == 0
    assert post(client, target, "plan", task)["status"] == "ask"
    applied = edit(client, target, 0, transfer)
    assert applied["aliases"] == preview["aliases"]
    assert post(client, target, "plan", task)["steps"][0]["id"] == "plant_disc"
    edit(client, target, 0, [{"op": "undo", "ref": 1}], status=409)
    undone = edit(client, target, 2, [{"op": "undo", "ref": 1}])
    assert not undone["aliases"] and undone["epoch"] == 3
    assert preferences(client, pid) == source
    edit(client, target, 3, [{"op": "undo", "ref": 1}], status=422)


def test_preference_conflict_and_rollback(client, pid):
    row = {"op": "alias", "id": "plant_disc", "word": "白色扇区"}
    original = edit(client, pid, 0, [row])
    edit(
        client,
        pid,
        1,
        [
            {"op": "disable", "id": "plant_datum"},
            {**row, "id": "plant_belt", "word": "白色扇区复查"},
        ],
        status=422,
    )
    assert preferences(client, pid) == original
    edit(client, pid, 1, [{**row, "word": "三角网格"}], status=422)
    edit(client, pid, 1, [{**row, "word": "上传文件"}], status=422)
    assert preferences(client, pid) == original
    disabled = edit(client, pid, 1, [{"op": "disable", "id": "plant_disc"}])
    assert disabled["disabled"] == ["plant_disc"]
    post(
        client,
        pid,
        "plan",
        {"task": "白色扇区", "manual": ["plant_disc"], "demo": True},
        422,
    )
    restored = edit(client, pid, 2, [{"op": "undo", "ref": 2}])
    assert restored["disabled"] == []


def test_preference_expiry(client, pid, monkeypatch):
    epoch = 1900000000
    monkeypatch.setattr(policy, "time", lambda: epoch)
    source = {"task": "复核灰扇时窗", "demo": True}
    rules = edit(
        client,
        pid,
        0,
        [{"op": "alias", "id": "plant_disc", "word": "灰扇时窗", "days": 1}],
    )
    assert rules["active"][0]["until"] == epoch + 86400
    epoch += 86399
    p = post(client, pid, "plan", source)
    assert p["status"] == "matched"
    epoch += 1
    assert not preferences(client, pid)["aliases"]
    assert post(client, pid, "plan", source)["status"] == "ask"
    execute(client, pid, source, p, 409)
    assert not history(client, pid)


def test_preference_correction(client, pid):
    task = "请核查分组规则"
    body = {"task": task, "demo": True}
    assert post(client, pid, "plan", body)["status"] == "ask"
    prefer = {"op": "prefer", "id": "plant_screen", "task": task}
    state = edit(client, pid, 0, [prefer])
    assert task not in json.dumps(state, ensure_ascii=False)
    chosen = post(client, pid, "plan", body)
    assert chosen["steps"][0]["id"] == "plant_screen"
    edit(client, pid, 1, [{**prefer, "op": "avoid"}])
    assert post(client, pid, "plan", body)["status"] == "ask"
    edit(client, pid, 2, [{"op": "undo", "ref": 2}])
    assert post(client, pid, "plan", body)["steps"][0]["id"] == "plant_screen"


def test_duplicate_and_file_repair(client, pid):
    body = chained(client)
    plan = post(client, pid, "plan", body)
    first = execute(client, pid, body, plan)
    assert execute(client, pid, body, plan)["rid"] == first["rid"]
    assert len(history(client, pid)) == 1
    root = client.workspace / pid / "studio"
    corrupt = root / first["rid"] / "advisor.json"
    original = corrupt.read_bytes()
    corrupt.write_bytes(b"broken")
    broken = client.get(f"/api/studio/{pid}/1/runs/{first['rid']}/advisor.json")
    assert broken.status_code in {403, 422}
    repaired = execute(client, pid, body, plan)
    assert first["rid"] != repaired["rid"]
    assert (root / repaired["rid"] / "advisor.json").read_bytes() == original
    assert corrupt.read_bytes() == b"broken"
    assert execute(client, pid, body, plan)["rid"] == repaired["rid"]
    assert len(history(client, pid)) == 2


def test_source_revocation(client, pid):
    sha = hashlib.sha256(b"synthetic photo A").hexdigest()
    material = examples(client, "plant_photos")
    material["plant_photos"]["photos"][0]["sha256"] = sha
    material["plant_photos"]["photos"][1]["sha256"] = sha
    body = {"task": "现场照片去重", "inputs": material}
    saved = [{**body, "task": t} for t in (body["task"], "检查同号照片")]
    prior = [post(client, pid, "plan", order) for order in saved]
    assert all(p["status"] == "matched" for p in prior)
    row = execute(client, pid, body)
    assert sha in row["result"]["data"]["source_hashes"]
    detail = f"/api/studio/{pid}/1/runs/{row['rid']}"
    assert client.get(detail).status_code == 200
    client.post(
        f"/api/studio/{pid}/1/run/v102",
        json={"hash": sha, "action": "撤回", "proof": "撤回合成案例素材"},
    ).raise_for_status()
    for url in (detail, detail + "/advisor.json"):
        assert client.get(url).status_code in {403, 422}
    for order, previous in zip(saved, prior, strict=True):
        blocked = post(client, pid, "plan", order)
        assert blocked["status"] == "blocked" and not blocked["token"]
        execute(client, pid, order, plan=previous, status=422)
    assert len(history(client, pid)) == 1
