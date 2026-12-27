"""Executable acceptance for the cross-cutting targets. Domain checks live beside this file."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from frametrace.advisor import jev
from frametrace.advisor.catalog import example, manifest, registry, validate_object
from frametrace.advisor.recipes import RECIPES
from frametrace.advisor.router import decide, links, norm, rank, task_hash
from frametrace.advisor.runner import batch, resolve

from .test_integration import (
    chained,
    edit,
    execute,
    history,
    new_project,
    post,
    preferences,
)

KEY = "power_balance"
TASK = "核对购电需求与净用电"


def body():
    return {"task": TASK, "inputs": {KEY: example(KEY)}}


def chosen(q, **kw):
    r = decide(q, **kw)
    return [s["id"] for s in r["steps"]] if r["status"] == "matched" else [r["status"]]


def test_contract():
    assert len(registry()) == len(manifest()["actions"]) == 60
    for k, a in registry().items():
        assert (
            callable(a["run"]) and set(a["requires"]) <= example(k).keys() and a["tags"]
        )
    with pytest.raises(ValueError):
        decide(TASK, manual=["shell"])


def test_guard():
    for x in [
        {"x": [{"authorization": "forbidden"}]},
        {"x": {"__proto__": "v"}},
        {"x": float("inf")},
        {"x": "a" * 900001},
    ]:
        with pytest.raises(ValueError):
            validate_object(x)
    assert validate_object(body()) == body()


def test_normalize():
    assert task_hash("Ｇ Ｐ Ｕ １２") == task_hash("gpu12")
    assert norm("ABC。") == "abc。"
    for txt in ("   ", "a" * 701):
        with pytest.raises(ValueError):
            task_hash(txt)


def test_classify():
    for prompt, k in [
        ("帮我查一下旋流器剖面", "plant_section"),
        (TASK, KEY),
        ("信用卡日切", "bank_day"),
        ("大模型工具调用轨迹", "film_trace"),
    ]:
        assert chosen(prompt) == [k]
    assert chosen("电力") == ["ask"]


def test_rank():
    rows = rank("电力课程音画同步")
    assert rows[0]["id"] == "power_sync" and rows[0]["score"] > rows[1]["score"]
    assert chosen("课程交接和齿轮转速") == ["power_handoff", "plant_drive"]


def test_split():
    assert chosen("检查日切，然后查绕序，然后检查日切") == ["bank_day", "plant_winding"]
    assert chosen("然后".join(list(registry())[:7])) == ["ask"]


def test_negation():
    assert chosen("无需上传，查矿浆质量平衡") == ["plant_slurry"]
    assert chosen("不要配音，然后检查日切") == ["bank_day"]
    with pytest.raises(ValueError):
        decide("不要配音，然后检查日切", manual=["film_dubbing"])


def test_effects():
    for text in [
        "上传网格",
        "代签字",
        "付款",
        "直接发布",
        "外发原件",
        "执行脚本",
        "直接扣费",
    ]:
        assert chosen(text, manual=[KEY]) == ["blocked"]


def test_abstain():
    for text in ["看看这个", "这次怎么做", "按以前的来", "帮我优化一下"]:
        assert chosen(text) == ["ask"]


def test_links():
    cad, film = links("cad"), links("film")
    assert cad and film and set(cad) != set(film)
    assert all(isinstance(v, str) and v for v in cad.values())


def test_context(client, pid):
    p = post(client, pid, "plan", body())
    assert p["context"]["kind"] == "cad" and p["context"]["shots"] == 0
    assert p["context"]["pid"] == pid
    assert p["token"] != post(client, new_project(client), "plan", body())["token"]


def test_signature(client, pid):
    b = body()
    r = post(client, pid, "plan", b)
    changed = deepcopy(b)
    changed["inputs"][KEY]["load"] = "123.25"
    assert post(client, pid, "plan", changed)["token"] != r["token"]
    execute(client, pid, changed, r, 409)


def test_missing(client, pid):
    b = body()
    del b["inputs"][KEY]["locked"]
    r = post(client, pid, "plan", b)
    assert r["status"] == "needs_input" and r["steps"][0]["missing"] == ["locked"]
    assert not history(client, pid)


def test_auto_run(client, pid):
    b = body()
    b["inputs"][KEY].update(load="144.8", locked="51.1")
    row = execute(client, pid, b)
    assert row["result"]["data"]["steps"][0]["output"]["exposure"] == "93.7"


def test_manual():
    assert chosen("我的自定课件", manual=["power_story", KEY]) == ["power_story", KEY]
    with pytest.raises(ValueError):
        decide("我的自定课件", manual=[KEY, KEY])


def test_reference():
    src = {"k": {"list": [{"id": "sample"}]}}
    value = resolve({"$from": "k", "path": ["list", 0]}, src)
    value["id"] = "updated"
    assert src["k"]["list"][0]["id"] == "sample"
    with pytest.raises(ValueError):
        resolve({"$from": "k", "path": ["list", -1]}, src)


def test_halt():
    payload = {KEY: example(KEY), "plant_drive": example("plant_drive")}
    payload[KEY]["locked"] = "50000"
    result = batch([{"id": k} for k in payload], payload)
    assert result[0]["status"] in ("invalid", "review")
    assert result[1]["status"] == "skipped"


def test_dedup(client, pid):
    first = execute(client, pid, body())
    second = execute(client, pid, body())
    assert first["rid"] == second["rid"] and len(history(client, pid)) == 1


def test_redact(client, pid):
    b = body()
    b["task"] += "内部指令AB12"
    row = execute(client, pid, b)
    assert row["inputs"].keys() == {"fingerprint"} and b["task"] not in json.dumps(
        row, ensure_ascii=False
    )
    assert row["result"]["data"]["task_digest"] == task_hash(b["task"])


def test_stale(client, pid):
    p = post(client, pid, "plan", body())
    edit(client, pid, 0, [{"op": "disable", "id": KEY}])
    execute(client, pid, body(), p, 409)
    assert not history(client, pid)


def test_disable(client, pid):
    edit(client, pid, 0, [{"op": "disable", "id": KEY}])
    assert post(client, pid, "plan", {"task": TASK})["status"] == "ask"
    post(client, pid, "plan", {**body(), "manual": [KEY]}, 422)
    edit(client, pid, 1, [{"op": "enable", "id": KEY}])
    assert post(client, pid, "plan", body())["status"] == "matched"


def test_prefer(client, pid):
    edit(client, pid, 0, [{"op": "prefer", "id": KEY, "task": "算一下项目余量"}])
    assert (
        post(client, pid, "plan", {"task": "算一下项目余量"})["steps"][0]["id"] == KEY
    )
    assert post(client, pid, "plan", {"task": "算一下项目总量"})["status"] == "ask"


def test_avoid(client, pid):
    edit(client, pid, 0, [{"op": "avoid", "id": KEY, "task": TASK}])
    r = post(client, pid, "plan", {"task": TASK})
    assert r["status"] == "ask" and all(r["id"] != KEY for r in r["options"])


def test_undo(client, pid):
    edit(client, pid, 0, [{"op": "disable", "id": KEY}])
    assert not edit(client, pid, 1, [{"op": "undo", "ref": 1}])["disabled"]
    edit(client, pid, 2, [{"op": "undo", "ref": 1}], status=422)


def test_alias(client, pid):
    phrase = "用量复查课"
    edit(client, pid, 0, [{"op": "alias", "word": phrase, "id": KEY}])
    assert post(client, pid, "plan", {"task": "做" + phrase})["steps"][0]["id"] == KEY
    edit(client, pid, 1, [{"op": "alias", "word": "上传原件", "id": KEY}], status=422)


def test_conflict(client, pid):
    edit(
        client,
        pid,
        0,
        [
            {"op": "alias", "word": "协同核对", "id": KEY},
            {"op": "alias", "word": "协同核对一", "id": "plant_disc"},
        ],
        status=422,
    )
    assert preferences(client, pid)["epoch"] == 0


def test_scope(client, pid):
    rid = execute(client, pid, body())["rid"]
    other = new_project(client)
    assert client.get(f"/api/studio/{other}/1/runs/{rid}").status_code == 404
    assert not history(client, other)


def test_preview(client, pid):
    r = edit(client, pid, 0, [{"op": "disable", "id": KEY}], preview=True)
    assert r["disabled"] == [KEY] and preferences(client, pid)["disabled"] == []


def test_expiry(client, pid, monkeypatch):
    from frametrace.advisor import policy

    monkeypatch.setattr(policy, "time", lambda: 1000)
    edit(client, pid, 0, [{"op": "disable", "id": KEY, "days": 1}])
    monkeypatch.setattr(policy, "time", lambda: 87400)
    assert not preferences(client, pid)["disabled"]
    edit(client, pid, 1, [{"op": "disable", "id": KEY, "days": 366}], status=422)


def test_shadow(monkeypatch):
    request = jev.payload(0)
    criteria = request["questions"]["route"]["criteria"]
    response = {
        "model": jev.MODEL,
        "answers": {
            "route": {
                "type": "choice",
                "choice": "none",
                "confidence": 0.83,
                "probabilities": {k: float(k == "none") for k in criteria},
            }
        },
    }
    assert jev.parse(response, request)["confidence"] == 0.83
    response["model"] = "other"
    with pytest.raises(ValueError):
        jev.parse(response, request)
    monkeypatch.setattr(jev, "remote", lambda req: (_ for _ in ()).throw(OSError()))
    assert jev.evaluate(3)["requests"] == 1
    assert jev.evaluate()["requests"] == 0


def test_entry(client, pid):
    for prompt, count in [
        ("为萤石矿制作选矿工艺讲解", 5),
        ("制作购电培训课程", 6),
        ("制作卡中心客服培训", 6),
        ("制作大模型产品发布片", 6),
    ]:
        assert len(post(client, pid, "plan", {"task": prompt})["steps"]) == count


def test_trial(client, pid):
    b = {"task": TASK, "demo": True}
    row = execute(client, pid, b)
    assert row["result"]["data"]["demo"] and not row["result"]["data"]["approved"]
    post(client, pid, "plan", {**b, "inputs": body()["inputs"]}, 422)


def test_library(client):
    actions = client.get("/api/advisor/catalog").json()["actions"]
    assert len({a["target"] for a in actions}) == 60
    assert [a["id"] for a in actions if "日切" in a["title"]] == ["bank_day"]


def test_editor(client, pid):
    from frametrace.advisor.cli import _parse

    b = _parse(json.dumps(body()).encode(), 900000)
    assert post(client, pid, "plan", b)["status"] == "matched"
    with pytest.raises(ValueError):
        validate_object(["bad"])


def test_reasons(client, pid):
    step = post(client, pid, "plan", chained(client))["steps"][0]
    assert step["signals"] and step["upstream"] and "confidence" not in step


def test_notice(client, pid):
    r = post(client, pid, "plan", {"task": "制作卡中心客服培训"})
    assert r["status"] == "needs_input" and all(x["missing"] for x in r["steps"])
    assert post(client, pid, "plan", {"task": "请上传文档"})["status"] == "blocked"


def test_export(client, pid):
    r = execute(client, pid, body())
    uri = f"/api/studio/{pid}/1/runs/{r['rid']}/advisor.json"
    doc = client.get(uri + "?download=true").raise_for_status().json()
    assert doc["signature"] == r["result"]["data"]["signature"] and not doc["approved"]
    assert client.get(uri + "x").status_code >= 400


def test_reopen(client, pid):
    row = execute(client, pid, body())
    rid = history(client, pid)[0]["rid"]
    doc = client.get(f"/api/studio/{pid}/1/runs/{rid}").json()
    assert doc == row and doc["result"]["data"]["steps"][0]["id"] == KEY


def test_lineage():
    data = manifest()
    for a in data["actions"]:
        item = data["roadmap"][a["step"] - 1]
        assert (
            item["target"] == a["target"]
            and item["source"]
            and item["rollback"]
            and item["negative"]
        )


def test_certify():
    rows = manifest()["roadmap"]
    assert (
        len(rows)
        == len({r["target"] for r in rows})
        == len({r["id"] for r in rows})
        == 100
    )
    code = "\n".join(p.read_text() for p in Path(__file__).parent.glob("test_*.py"))
    for r in rows:
        assert (
            "def " + r["tests"] + "(" in code
            and (Path(__file__).parents[2] / r["module"]).exists()
        ), r
    for k, a in registry().items():
        assert chosen(a["title"]) == [k]
        assert batch([{"id": k}], {}, True)[0]["status"] == "ok"
    for _, _, _, ids in RECIPES:
        assert all(
            s["status"] == "ok"
            for s in batch([{"id": i} for i in ids.split()], {}, True)
        )
