"""Exercise the user-facing snapshot/metadata boundaries with isolated workspaces."""

import json, hashlib, shutil, sqlite3, subprocess
from pathlib import Path
from zipfile import ZipFile
import pytest
from fastapi.testclient import TestClient
from frametrace.app import create_app
from frametrace.store import Store
from frametrace import vault
from frametrace.projects import sample


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("desk")
    store = Store(root)
    store.close()
    with TestClient(create_app(root), headers={"x-frametrace": "local"}) as c:
        c.root = root
        yield c


def new(c, kind="film"):
    return (
        c.post(
            "/api/new",
            data=dict(kind=kind, title="测试单", text="工程厚度为 16 毫米。保持原样。"),
        )
        .raise_for_status()
        .json()
    )


def desk(p):
    return "/api/desk/" + p["pid"]


def save(c, p):
    return (
        c.put(f"/api/p/{p['pid']}/{p['v']}", json=p["data"]).raise_for_status().json()
    )


def test_brief(client):
    p = new(client)
    url = desk(p)
    d = dict(base=1, audience="讲师", goal="判断厚度", scope="内部")
    assert client.put(url + "/brief", json=d).status_code == 200
    assert client.put(url + "/brief", json={**d, "goal": " "}).status_code == 422
    p["data"]["title"] = "改过"
    save(client, p)
    rec = client.get(url + "/records").json()[0]
    assert rec["outdated"] and rec["data"] == d
    assert client.put(url + "/brief", json=d).status_code == 409


def test_search(client):
    rows = client.get("/api/desk/search?q=B03").json()
    assert any(r["field"] == "S03 出处" for r in rows)
    assert not client.get("/api/desk/search?q=B03&kind=cad").json()
    assert not client.get("/api/desk/search", params={"q": "%_'"}).json()


def test_fork(client):
    p = new(client)
    folder = client.root / p["pid"] / "assets"
    folder.mkdir(parents=True)
    key = hashlib.sha256(b"proxy").hexdigest() + ".png"
    (folder / key).write_bytes(b"proxy")
    p["data"]["shots"][0]["asset"] = key
    p = save(client, p)
    url = desk(p) + "/fork"
    p["data"]["shots"][0]["text"] = "新版"
    save(client, p)
    child = client.post(url, json=dict(v=2, title="副本")).raise_for_status().json()
    assert child["data"]["shots"][0]["text"] != "新版" and child["v"] == 1
    assert (client.root / child["pid"] / "assets" / key).read_bytes() == b"proxy"
    (folder / key).write_bytes(b"changed")
    count = len(client.get("/api/projects").json())
    assert client.post(url, json=dict(v=2, title="副本")).status_code == 422
    assert len(client.get("/api/projects").json()) == count


def test_archive(client):
    p = new(client)
    url = desk(p) + "/archive"
    for archived in (True, False):
        assert client.put(url, json=dict(v=1, archived=archived)).status_code == 200
        result = client.get("/api/desk/search", params={"archived": archived}).json()
        assert any(r["pid"] == p["pid"] for r in result)
        assert all(
            r["pid"] != p["pid"]
            for r in client.get(
                "/api/desk/search", params={"archived": not archived}
            ).json()
        )
    assert client.put(url, json=dict(v=2, archived=True)).status_code == 409


def test_diff(client):
    p = new(client, "heat")
    url = desk(p) + "/diff"
    client.post(f"/api/p/{p['pid']}/1/heat/2").raise_for_status()
    a = client.get(url + "?left=1&right=2").json()
    b = client.get(url + "?left=2&right=1").json()
    assert all(x["path"].startswith(("heat", "shots.S03", "shots.S04")) for x in a)
    assert len(a) >= 5 and a[-1]["before"] == b[-1]["after"]
    assert client.get(url + "?left=1&right=3").status_code == 404


def test_impact(client):
    p = new(client, "heat")
    url = desk(p) + "/1/impact"
    d = p["data"]
    d["shots"][2]["lexicon"] = {"K": "开尔文"}
    assert [x["sound"] for x in client.post(url, json=d).json()["shots"]] == [
        False,
        False,
        True,
        False,
    ]
    d["shots"][2]["lexicon"] = {}
    d["shots"][2]["narration"] = "修改旁白"
    r = client.post(url, json=d).json()
    assert [x["sound"] for x in r["shots"]] == [False, False, True, False]
    assert r["shots"][2]["visual"] and not r["shots"][2]["reuse"]
    d["theme"] = "paper"
    assert all(x["visual"] for x in client.post(url, json=d).json()["shots"])
    d["shots"][1]["text"] = "非法改动"
    assert client.post(url, json=d).status_code == 422


def test_drafts(client):
    p = new(client)
    url = desk(p) + "/drafts"
    for title in ["计划一", "计划二"]:
        p["data"]["title"] = title
        client.post(
            url, json=dict(base=1, name=title, data=p["data"])
        ).raise_for_status()
    p["data"]["shots"][0]["quote"] = "替换原文"
    assert (
        client.post(url, json=dict(base=1, name="无效", data=p["data"])).status_code
        == 422
    )
    assert [r["data"]["name"] for r in client.get(url).json()] == ["计划二", "计划一"]
    assert client.get("/api/p/" + p["pid"]).json()["v"] == 1


def test_merge(client):
    p = new(client)
    url = desk(p)
    draft = client.post(
        url + "/drafts",
        json=dict(base=1, name="备选", data={**p["data"], "title": "本地"}),
    ).json()["id"]
    p["data"]["shots"][0]["text"] = "远端内容"
    p = save(client, p)
    r = client.post(url + "/merge", json=dict(draft=draft)).json()
    assert not r["conflicts"] and r["candidate"]["title"] == "本地"
    assert r["candidate"]["shots"][0]["text"] == "远端内容"
    p["data"]["title"] = "远端"
    save(client, p)
    r = client.post(url + "/merge", json=dict(draft=draft)).json()
    assert r["candidate"] is None and r["conflicts"][0]["path"] == "title"


def test_evidence(client):
    p = new(client)
    url = desk(p) + "/evidence"
    d = dict(v=1, object="S01", source="示例原图", category="同类参考", rights="仅内部")
    for source in ["厂家 A", "样本 B"]:
        client.post(url, json={**d, "source": source}).raise_for_status()
    assert client.post(url, json={**d, "object": "S44"}).status_code == 422
    assert client.post(url, json={**d, "rights": "未知"}).status_code == 422
    assert (
        len(client.get(url).json()) == 2
        and client.get(url).json()[0]["data"]["rights"] == "仅内部"
    )


def test_links(client):
    p = new(client, "flange")
    url = desk(p) + "/links"
    # Create a synthetic legacy reference without invoking the renderer.
    data = sample("heat").model_dump()
    data["heat"] = None
    for idx, v in enumerate((1, 99)):
        data["shots"][idx]["source"] = f"STEP · {p['pid'][:8]} / R{v}"
    from uuid import uuid4

    with sqlite3.connect(client.root / "workspace.sqlite") as db:
        db.execute(
            "insert into revision(pid,v,body,reason) values(?,1,?,'旧引用')",
            (uuid4().hex, json.dumps(data)),
        )
    assert {x["status"] for x in client.get(url).json()} == {"当前", "未确认"}
    p["data"]["params"]["thickness"] = 15
    save(client, p)
    assert {x["status"] for x in client.get(url).json()} == {"滞后", "未确认"}


def test_asof(client):
    url = "/api/desk/events"
    base = dict(
        ticket="Q7",
        event_cut="09:21",
        knowledge_cut="09:22",
        events=[
            dict(ticket="Q7", occurred="09:20", known="09:20", state="待核"),
            dict(ticket="Q7", occurred="09:21", known="09:23", state="成功"),
            dict(ticket="B", occurred="09:22", known="09:22", state="另一笔"),
        ],
    )
    assert client.post(url, json=base).json()["state"] == "待核"
    assert (
        client.post(url, json={**base, "knowledge_cut": "09:23"}).json()["state"]
        == "成功"
    )
    pid = client.post(url, json={**base, "create": True}).json()["pid"]
    assert not any(k in client.get("/api/p/" + pid).text for k in ("另一笔", "成功"))
    assert (
        client.post(url, json={**base, "ticket": "A", "create": True}).status_code
        == 422
    )
    assert client.post(url, json={**base, "event_cut": "77:99"}).status_code == 422


def test_batch(client):
    url = "/api/desk/jobs"
    job = {"pid": new(client, "panel")["pid"], "v": 1}
    initial = next(r for r in client.get(url).json() if r["status"] == "ready")
    res = client.post(
        url,
        json={
            "jobs": [
                job,
                job,
                {**job, "v": 9},
                {"pid": initial["pid"], "v": initial["v"]},
            ]
        },
    ).json()
    assert [r["submitted"] for r in res] == [True, False, False, False]
    assert res[2]["status"] == "stale" and res[-1]["status"] == "ready"
    assert client.post(url, json={"jobs": [job] * 13}).status_code == 422


def test_vault(tmp_path):
    source = tmp_path / "old"
    s = Store(source)
    s.close()
    p = s.listing()[0]["pid"]
    old = s.read(p)[1]
    assert s.save(p, 1, old.model_copy(update={"title": "备份前改名"}), "改名") == 2
    asset = source / p / "assets" / "test.bin"
    asset.parent.mkdir(exist_ok=True)
    asset.write_bytes(b"sample")
    archive = tmp_path / "vault.zip"
    vault.backup(source, archive)
    assert vault.verify(archive)["projects"] == 3
    dest = tmp_path / "new"
    frozen = hashlib.sha256(archive.read_bytes()).digest()
    vault.restore(archive, dest)
    assert hashlib.sha256(archive.read_bytes()).digest() == frozen
    assert (dest / p / "assets" / "test.bin").read_bytes() == asset.read_bytes()
    store = Store(dest)
    assert store.read(p, 1)[1] == old
    assert store.read(p)[0] == 2 and store.read(p)[1].title == "备份前改名"
    store.close()
    with pytest.raises(ValueError):
        vault.restore(archive, source)
    with ZipFile(archive, "a") as z:
        z.writestr("extra", "unverified")
    with pytest.raises(ValueError):
        vault.verify(archive)


def test_guidance():
    path = Path(__file__).parents[1] / "client"
    if not shutil.which("node"):
        pytest.skip("需要 Node 执行 TypeScript 单测")
    script = """import {interpret} from './model.ts';
    import assert from 'node:assert/strict';
    const cad={params:{hole_count:8},shots:[]},film={params:null,shots:[{}]};
    for(const cmd of ['打开工程','engineering']) assert.equal(interpret(cmd,cad).go,'engineering')
    for(const cmd of ['精剪','edit']) assert.equal(interpret(cmd,film).go,'film')
    assert.equal(interpret('handoff',cad).go,'handoff')
    for(const cmd of ['别打开工程','精剪','不要把孔数改为6']) assert.ok(!interpret(cmd,cad).go&&!interpret(cmd,cad).set)
    assert.equal(interpret('停',cad).go,'stop');"""
    subprocess.run(
        ["node", "--experimental-strip-types", "--input-type=module", "-e", script],
        cwd=path,
        check=True,
    )


def test_conflicting_missing_lexicon(client):
    p = new(client)
    url = desk(p)
    p["data"]["shots"][0]["lexicon"] = {"mm": "毫米"}
    draft = (
        client.post(url + "/drafts", json=dict(base=1, name="读法", data=p["data"]))
        .raise_for_status()
        .json()["id"]
    )
    p["data"]["shots"][0]["lexicon"] = {"mm": "公厘"}
    save(client, p)
    r = client.post(url + "/merge", json=dict(draft=draft)).raise_for_status().json()
    assert r["candidate"] is None and r["conflicts"][0] == dict(
        path="shots.S01.lexicon.mm", base=None, local="毫米", latest="公厘"
    )
