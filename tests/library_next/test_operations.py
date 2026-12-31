"""Read-only tool index, plus four offline changes of real workbench input."""

import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.library_next import ROOT, catalog, examples, run
from frametrace.store import Store


@pytest.fixture(scope="module")
def local(tmp_path_factory):
    root = tmp_path_factory.mktemp("library")
    Store(root, build_samples=False).close()
    with TestClient(create_app(root), headers={"x-frametrace": "local"}) as api:
        projects = api.get("/api/projects").raise_for_status().json()
        pid = next(item["pid"] for item in projects if item["kind"] == "film")
        other = next(item["pid"] for item in projects if item["kind"] == "cad")
        yield api, pid, other


def test_93_increment(local):
    client, pid, _ = local
    installed = client.get("/api/library/catalog").raise_for_status().json()
    real = client.get("/api/studio/catalog").raise_for_status().json()
    assert len(real["tools"]) == len(installed["items"]) == 232
    actual = {r["id"]: r for r in real["tools"]}
    for row in installed["items"]:
        key = row["id"]
        assert (
            row["source_sha256"]
            == hashlib.sha256((ROOT / (key + ".py")).read_bytes()).hexdigest()
        )
        assert [row[k] for k in ("title", "version", "kind")] == [
            actual[key][k] for k in ("title", "version", "kind")
        ]
        assert row["fields"] == [x["label"] for x in actual[key]["fields"]]
        assert row["independent_acceptance"] is False
        assert row["access"]["external"] is False
        assert run(93, {**examples()[93], "query": key, "domain": ""})["matches"]
    q = client.get("/api/review/example/93").raise_for_status().json()
    result = (
        client.post(f"/api/review/{pid}/1/93", json=q)
        .raise_for_status()
        .json()["result"]
    )
    assert "n026" in {r["id"] for r in result["matches"]}
    assert not result["independent_acceptance"] and len(result["comparison"]) == 2
    assert installed["revision"] == result["revision"]


def test_93_negative():
    q = examples()[93]
    assert run(93, {**q, "query": "无此内容－NoTool999"})["state"] == "empty"
    for change in (
        {"revision": "stale"},
        {"domain": "bogus"},
        {"compare": ["n026", "n026"]},
        {"compare": ["n999"]},
        {"compare": ["v100", "n026", "n045", "n050"]},
        {"draft": {"id": "n026", "values": {"bad": 8}}},
        {"draft": {"id": "n045", "values": {}}},
    ):
        with pytest.raises(ValueError):
            run(93, {**q, **change})


def test_93_rollback():
    data = examples()[93]
    data["draft"] = {"id": "n026", "values": {"walls": []}}
    prefs = run(93, data)
    assert prefs["draft"]["changed"] and not prefs["draft"]["executed"]
    cleared = run(93, {**data, "query": "", "domain": ""})
    assert cleared["count"] == cleared["total"]
    assert (
        prefs["comparison"] == cleared["comparison"]
        and cleared["draft"] == prefs["draft"]
    )
    prefs["comparison"][0]["fields"].clear()
    assert run(93, data)["comparison"][0]["fields"]


def test_93_filters():
    all_items = catalog()["items"]
    for d in ["plant", "power", "bank", "film", "unlinked"]:
        actual = run(93, {**examples()[93], "query": "", "domain": d})
        assert actual["count"] == sum(
            (not t["domains"]) if d == "unlinked" else d in t["domains"]
            for t in all_items
        )
    item = next(t for t in all_items if t["id"] == "n026")
    test = {
        **examples()[93],
        "query": "Ｎ０２６",
        "kind": item["kind"],
        "version": item["target"],
        "tag": item["tags"][0],
    }
    assert any(m["id"] == "n026" for m in run(93, test)["matches"])


CHANGES = [
    (
        "plant",
        "n026",
        {
            "ports": [
                {"id": "inlet", "kind": "out", "medium": "矿浆", "point": [0, 0]},
                {"id": "outlet", "kind": "in", "medium": "矿浆", "point": [138, 0]},
            ]
        },
        {"ports": []},
    ),
    (
        "bank",
        "v417",
        {
            "questions": [
                {
                    "id": "Q01",
                    "shot": "S01",
                    "question": "本镜能否确定客户账户状态？",
                    "answer": "样例未给出账户状态。",
                }
            ]
        },
        {"questions": []},
    ),
    ("film", "n045", {"brief": "验证损失下降。回放样本需另计分母。"}, {"chapter": 0}),
    ("power", "n050", {"items": ["Q", "=", "2", "kW"]}, {"gap": 0}),
]


@pytest.mark.parametrize(("domain", "op", "change", "bad"), CHANGES)
def test_93_alternate_input(local, domain, op, change, bad):
    client, pid, other = local
    query = {**examples()[93], "domain": domain, "query": op}
    assert op in [t["id"] for t in run(93, query)["matches"]]
    job = f"/api/studio/{pid}/1/run/{op}"
    log = f"/api/library/{pid}/1/activity"
    before = client.post(job, json={}).raise_for_status().json()
    base = client.get(log).raise_for_status().json()["records"][op]
    assert base["mode"] == "default"
    after = client.post(job, json=change).raise_for_status().json()
    assert before["rid"] != after["rid"] and before["inputs"] != after["inputs"]
    assert before["files"] != after["files"]
    assert client.post(job, json=bad).status_code == 422
    latest = client.get(log).raise_for_status().json()
    assert latest["records"][op]["mode"] == "modified"
    assert latest["records"][op]["runs"] == base["runs"] + 1
    assert "矿浆" not in str(latest) and "客户" not in str(latest)
    assert op not in client.get(f"/api/library/{other}/1/activity").json()["records"]
    assert client.get(f"/api/library/{pid}/99/activity").status_code == 404
    for row in [before, after]:
        for file in row["files"]:
            raw = (
                client.get(f"/api/studio/{pid}/1/runs/{row['rid']}/{file['name']}")
                .raise_for_status()
                .content
            )
            assert hashlib.sha256(raw).hexdigest() == file["sha256"]


def test_93_revoked_not_exposed(local):
    client, pid, _ = local
    base = f"/api/studio/{pid}/1/run/"
    job = (
        client.post(base + "v100", json={"goal": "仅测试－不可回显"})
        .raise_for_status()
        .json()
    )
    checksum = job["files"][0]["sha256"]
    client.post(
        base + "v102", json={"hash": checksum, "action": "撤回", "proof": "本地样例"}
    ).raise_for_status()
    records = (
        client.get(f"/api/library/{pid}/1/activity")
        .raise_for_status()
        .json()["records"]
    )
    assert records["v100"] == {"mode": "restricted"}
    assert "不可回显" not in json.dumps(records, ensure_ascii=False)
