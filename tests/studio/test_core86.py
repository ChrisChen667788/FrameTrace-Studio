"""Regression gates for the local revision, media and workshop paths."""

import os, hashlib, sqlite3, subprocess, sys, json, shutil, io, zipfile
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from frametrace import intake86, vault, continuity, layers8, store
from frametrace.app import create_app
from frametrace.changes8 import issue, finish
from frametrace.projects import sample
from frametrace.production import defaults, compact
from frametrace.studio_ops import (
    n001,
    n002,
    n021,
    n022,
    n023,
    n025,
    n026,
    n094,
    v102,
    x101,
    x102,
    x103,
)
from frametrace.workbench import execute


def test_minimal_pairs_and_negative_scope(dbctx):
    assert n001.parse("选第六孔") == ("select", 6)
    assert n001.parse("孔数改成六孔") == ("set", 6)
    for x, key in [
        ("请提取图纸 PDF 尺寸", "v201"),
        ("请提取讲义 PDF 尺寸", "v104"),
        ("高亮第二孔", "n001"),
    ]:
        assert n002.classify(x, "cad")[0] == [key]
    assert n002.classify("先确认碰撞，然后取消", "cad")[1] == "已取消"
    assert n002.classify("帮我把图纸 PDF 邮寄出去", "cad")[0] == []
    with TestClient(
        create_app(dbctx.store.root), headers={"x-frametrace": "local"}
    ) as client:
        url = "/api/changes/" + dbctx.pid + "/1/suggest"
        q = "检查装配干涉，然后给铭牌打码"
        choices = (
            client.post(url, json={"text": q}).raise_for_status().json()["choices"]
        )
        assert {it["id"] for it in choices} >= {"v210", "v217"}
        with dbctx.store.tx() as db:
            assert q not in db.execute("select parts from routes86").fetchone()[0]
        assert dbctx.store.read(dbctx.pid)[0] == 1


def test_newer_preview_and_role(dbctx):
    c = dbctx
    one, two = [
        issue(c.store, c.pid, 1, c.project.model_copy(update={"title": t}))
        for t in ["甲", "乙"]
    ]
    with pytest.raises(ValueError):
        finish(c.store, c.pid, 1, one["token"], "accept")
    with pytest.raises(ValueError):
        finish(c.store, c.pid, 1, two["token"], "accept", "引导")
    assert finish(c.store, c.pid, 1, two["token"], "accept") == 2
    assert c.store.read(c.pid)[1].title == "乙"


def test_late_and_low_disk(dbctx, monkeypatch):
    c = dbctx
    marker = c.root / "master"
    marker.write_text("saved")

    def compile(p, stage, *_):
        stage.mkdir()
        (stage / "master").write_text("late")
        c.store.save(c.pid, 1, p.model_copy(update={"title": "新版"}), "race")
        return {}

    monkeypatch.setattr(store, "compile_project", compile)
    c.store.submit(c.pid, 1).result()
    assert marker.read_text() == "saved"
    assert next((c.root.parent / "quarantine").glob("*/master")).read_text() == "late"
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=1024))
    c.store.submit(c.pid, 2).result()
    assert "空间不足" in c.store.view(c.pid)["error"] and marker.read_text() == "saved"


def test_killed_worker_keeps_master_and_edit(dbctx):
    c = dbctx
    master = c.root / "master"
    master.write_bytes(b"v1")
    js = """from frametrace.store import Store
from pathlib import Path
import os,sys
s=Store(sys.argv[1]);pid=sys.argv[2];v,p=s.read(pid)
s.save(pid,1,p.model_copy(update=dict(title='work in progress')),'draft')
with s.tx() as db:db.execute("insert into build(pid,v,status) values(?,2,'running')",(pid,))
os._exit(17)
"""
    assert (
        subprocess.run([sys.executable, "-c", js, str(c.store.root), c.pid]).returncode
        == 17
    )
    reopened = store.Store(c.store.root)
    item = reopened.view(c.pid)
    assert item["status"] == "error" and item["data"]["title"] == "work in progress"
    assert master.read_bytes() == b"v1"
    reopened.close()


def test_public_grants_epoch_and_race(dbctx):
    c = dbctx
    h = hashlib.sha256(b"test").hexdigest()
    base = c.root.parent / "assets"
    base.mkdir(exist_ok=True)
    (base / (h + ".png")).write_bytes(b"test")
    path = f"/api/p/{c.pid}/ref/{h}.png"
    with TestClient(create_app(c.store.root), headers={"x-frametrace": "local"}) as cli:

        def grant():
            return (
                cli.post("/api/transfers/issue", json=dict(path=path))
                .raise_for_status()
                .json()["grant"]
            )

        def take(code):
            return cli.get(
                path + "?audience=external&permit=once", headers={"x-ft-grant": code}
            ).status_code

        def authorize(action):
            v102.run(c, dict(hash=h, action=action, proof="DOC", until="2099-01-01"))

        authorize("允许展示")
        stale = grant()
        authorize("撤回")
        assert cli.get(path).status_code == 403
        authorize("允许展示")
        assert take(stale) == 403
        with ThreadPoolExecutor(6) as pool:
            statuses = list(pool.map(take, [grant()] * 8))
            assert statuses.count(200) == 1 and statuses.count(403) == 7


def test_revoke_preexisting_derivatives(dbctx):
    c = dbctx
    p = c.project.model_copy(update=dict(reference="a" * 64 + ".png"))
    pid = c.store.create(p)
    path = c.store.root / pid / "1"
    path.mkdir(parents=True, exist_ok=True)
    names = ["narration.wav", "poster.jpg", "bundle.zip", "script.md", "movie.mp4"]
    for n in names:
        (path / n).write_bytes(b"fixture")
    with c.store.tx() as db:
        db.execute(
            "insert into build(pid,v,status,report) values(?,1,'ready','{}')", (pid,)
        )
    with TestClient(create_app(c.store.root)) as cli:
        urls = [f"/api/files/{pid}/1/" + n for n in names]
        assert [cli.get(u).status_code for u in urls] == [200] * len(urls)
        v102.run(c, dict(hash=p.reference[:64], action="撤回", proof="x"))
        assert [cli.get(u).status_code for u in urls] == [403] * len(urls)


def test_layers_and_cas_rollback(dbctx, tmp_path, monkeypatch):
    c = dbctx
    p = sample("heat")
    pid = c.store.create(p)
    with c.store.tx() as db:
        layers8.index(db, pid, 1, p)
        assert (
            db.execute("select count(*) from ft86_node where kind='track'").fetchone()[
                0
            ]
            == 4
        )
        assert db.execute(
            "select count(*) from ft86_node where kind='sentence'"
        ).fetchone()[0] >= len(p.shots)
    src = tmp_path / "backup.zip"
    vault.backup(c.store.root, src)
    a = tmp_path / "A"
    layers8.migrate(src, a)
    link = tmp_path / "pointer"
    continuity.switch(link, 0, c.store.root)
    continuity.switch(link, 1, a)
    monkeypatch.setenv("FT_POINTER", str(link))
    assert continuity.selected_root(None) == str(a)
    with pytest.raises(ValueError):
        continuity.switch(link, 1)
    continuity.switch(link, 2)
    assert continuity.selected_root(None) == str(c.store.root)
    with c.store.tx() as db:
        db.execute("update ft86_node set parent='ghost' where kind='sentence'")
        with pytest.raises(ValueError):
            layers8.index(db, pid, 1, p)


def test_drive_alias_relink_undo(tmp_path):
    a = tmp_path / "old"
    b = tmp_path / "new"
    a.mkdir()
    b.mkdir()
    (a / "part.txt").write_text("data")
    (b / "part.txt").write_text("same name")
    (b / "renamed.txt").write_text("data")
    (b / "empty").touch()
    (b / "p.icloud").touch()
    (b / "link").symlink_to(a / "part.txt")
    start = intake86.scan(a, "A")
    new = intake86.scan(b, "B")
    assert {s["state"] for s in new} == {"空文件", "云占位", "已读取", "隔离"}
    plan = intake86.pair(start, new)
    db = tmp_path / "map"
    assert (
        intake86.transact(db, 0, start, plan, plan["digest"])["active"][0]["target"]
        == "renamed.txt"
    )
    assert intake86.transact(db, 1)["active"] == start
    (b / "renamed.txt").unlink()
    with pytest.raises(ValueError):
        intake86.transact(
            db, 2, start, intake86.pair(start, intake86.scan(b, "B")), plan["digest"]
        )
    with pytest.raises(ValueError):
        intake86.scan(tmp_path / "absent", "x")


def test_office_and_step_preflight():
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as z:
        z.writestr(
            "ppt/slides/slide5.xml",
            '<sld show="0"><font typeface="Example"/><t>缺□</t></sld>',
        )
        z.writestr(
            "ppt/slides/_rels/slide5.xml.rels",
            '<rels><r TargetMode="External"/></rels>',
        )
    x = intake86.metadata("work.pptx", raw.getvalue())
    assert x["external"] == 1 and len(x["warnings"]) == 3 and x["fonts"] == ["Example"]
    assert intake86.metadata("part.step", b"SI_UNIT(.MILLI.,.METRE.)")[
        "length_units"
    ] == [".MILLI."]


def test_citation_chain_and_reclassification(dbctx):
    c = dbctx
    with TestClient(create_app(c.store.root), headers={"x-frametrace": "local"}) as cli:
        base = f"/api/studio/{c.pid}/1"

        def run(op, values={}):
            return (
                cli.post(base + "/run/" + op, data={"input": compact(values)})
                .raise_for_status()
                .json()
            )

        run("n021")
        run("n022")
        run("n023", dict(reviewer="A", until="2099-01-01"))
        rid = run("x101")["rid"]
        url = base + "/runs/" + rid + "/review.srt"
        assert "C01" in cli.get(url).content.decode()
        run("n023", dict(reviewer="B", until="2099-01-01"))
        assert cli.get(url).status_code == 403
        rid = run("n024")["rid"]
        run("n021", dict(rev="B"))
        assert cli.get(base + "/runs/" + rid + "/lecture.md").status_code == 403
        run("n022")
        run("n023", dict(reviewer="C", until="2099-01-01"))


def test_customer_page_ocr_and_units(fake_ctx):
    c = fake_ctx
    prior = {}
    c.latest = prior.get
    for m in [n021, n022, n023]:
        d = defaults(m.SPEC)
        if m == n023:
            d.update(reviewer="QA", until="2099-01-01")
        prior[m.__name__[-4:]] = m.run(c, d)
    for fault in (
        dict(customer="other"),
        dict(page=9),
        dict(unit="K"),
        dict(method="ocr", confidence=0.86),
        dict(end=120),
    ):
        d = json.loads(compact(defaults(x101.SPEC)))
        d["segments"][0].update(fault)
        with pytest.raises(ValueError):
            x101.run(c, d)


def test_flow_calendar_and_impact(fake_ctx):
    c = fake_ctx
    flow = json.loads(compact(defaults(n026.SPEC)))
    flow["ports"][0]["axis"] = [-1, 0]
    with pytest.raises(ValueError):
        n026.run(c, flow)
    calendar = defaults(x102.SPEC)
    student = x102.run(c, calendar)
    teacher = x102.run(c, calendar | dict(role="讲师"))
    assert (
        student["data"] == teacher["data"]
        and "答案" not in student["rows"][0]
        and "答案" in teacher["rows"][0]
    )
    assert teacher["rows"][0]["业务日"] == "2026-01-30"
    assert (
        x102.run(c, calendar | dict(opened=["2026-02-01"]))["rows"][0]["业务日"]
        == "2026-02-01"
    )
    with pytest.raises(ValueError):
        x102.run(c, calendar | dict(ticket="other"))
    calc = n025.run(c, defaults(n025.SPEC))
    c.latest = lambda _: calc
    args = json.loads(compact(defaults(x103.SPEC)))
    assert len(x103.run(c, args)["data"]["changed"]) == 9
    (c.out / "revision.zip").unlink()
    args["nodes"][0]["locked"] = True
    assert (
        x103.run(c, args)["data"]["blocked"] and not (c.out / "revision.zip").exists()
    )


def test_extension_timeout(dbctx, monkeypatch):
    d = defaults(n094.SPEC)
    n094.run(dbctx, d)
    monkeypatch.setattr(n094, "WORKER", "import time; time.sleep(5)")
    with pytest.raises(ValueError, match="扩展中断"):
        n094.run(dbctx, d | dict(action="运行"))


def test_coupled_bound_solver(fake_ctx):
    from frametrace.studio_ops import x211

    d = json.loads(compact(defaults(x211.SPEC)))
    d["parts"].append(dict(d["parts"][2], id="C04", drive=8))
    with pytest.raises(ValueError, match="欠约束"):
        x211.run(fake_ctx, d)
    d["stops"].append(dict(joint="C04", reference="C03", low=-5, high=2))
    assert x211.run(fake_ctx, d)["data"]["parts"][-1]["limits"] == [-9, 18]
    d["parts"][-1].update(drive=15)
    with pytest.raises(ValueError, match="越界"):
        x211.run(fake_ctx, d)
    d["stops"].append(dict(joint="C04", reference="C03", low=5, high=8))
    with pytest.raises(ValueError, match="无解"):
        x211.run(fake_ctx, d)


def test_compound_and_schedule_scope():
    assert n002.classify("Schedule preventive maintenance next month", "cad")[0] == []
    assert len(n002.split("outline a lesson for next week")) == 1
    assert len(n002.split("outline a course and register a plugin")) == 2
    assert n002.classify("请登记这张工程图，顺便注明修订日期", "cad")[0] == ["v200"]
    assert n002.classify("请安排一次白棚产品展示", "cad")[0] == ["v302"]
    assert n002.classify("把机构拆开展示并且停止处理", "cad")[0] == []
    assert (
        n002.classify(
            "Send the standard product showcase with a white studio backdrop to my account",
            "cad",
        )[0]
        == []
    )
