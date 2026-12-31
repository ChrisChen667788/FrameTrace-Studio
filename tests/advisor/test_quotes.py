"""All amounts, supplier letters and identities below are deliberately fictitious."""

import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from hashlib import sha256
from time import time

import pytest

from frametrace.advisor import quotes
from frametrace.advisor.catalog import example
from frametrace.advisor.router import scene_key, task_hash
from frametrace.art_review import bridge
from frametrace.art_review.scene import PROVIDERS, Scene
from frametrace.enterprise8.art_budget import schema

from .test_integration import edit, post, preferences

TASK = "检查三角网格绕序"
SCOPE = {"user": "operator1", "stage": "model", "evidence": "mesh"}
ACTION = "plant_winding"


def raw(data):
    return json.dumps(data, ensure_ascii=False).encode()


class Bundle:
    def __init__(self, folder, workspace, pid, env):
        self.folder = folder
        self.workspace = workspace
        self.pid = pid
        self.env = env
        self.now = int(time())
        self.scene = Scene.parse(
            {
                "task": "test-scene",
                "prompt": "仅测试",
                "camera": "正面",
                "constraints": "保留尺寸",
                "width": 64,
                "height": 48,
            }
        )
        self.config = {
            name: {
                "model": "example-" + name,
                "revision": "demo-1",
                "port": 12801 + i,
                "maxCents": 11,
                "timeoutS": 10,
            }
            for i, name in enumerate(PROVIDERS)
        }
        self.configpath = folder / "adapters.json"
        env.setenv("FT_ART_CONFIG", str(self.configpath))
        self.configpath.write_bytes(raw(self.config))
        self.path = folder / "control.json"
        self.book = {
            "schema": quotes.BOOK,
            "project": pid,
            "revision": 1,
            "checked": self.now,
            "mode": "fixture",
            "reviewer": "test-reviewer",
            "task": task_hash(TASK),
            "scene": scene_key(SCOPE),
            "sheet": {
                "ref": "Q-TEST",
                "currency": "CNY",
                "cap": 200,
                "spent": 4,
                "expires": self.now + 600,
                "items": [],
            },
            "sources": [],
        }
        self.add_art()

    def add_art(self):
        plan = bridge.estimate(
            self.workspace / self.pid / "art-review" / "1", self.scene, self.config
        )
        self.book["sheet"]["items"] = [{"id": ACTION, "quantity": 2, "art": plan}]
        self.lines = [
            {
                "schema": quotes.LINE,
                "mode": "fixture",
                "ref": "TEST-" + p["id"],
                "provider": p["id"],
                "id": ACTION,
                "issued": self.now - 5,
                "expires": self.now + 1200,
                "currency": "CNY",
                "quantity": 2,
                "unit": p["maxCents"],
                "total": 2 * p["maxCents"],
                "contract": plan["contract"],
                "referenceSha256": plan["referenceSha256"],
                "model": p["model"],
                "revision": p["revision"],
            }
            for p in plan["providers"]
        ]

    def originals(self):
        self.book["mode"] = "reviewed"
        for row in self.lines:
            content = b"TEST ONLY. Not a vendor quotation. " + row["provider"].encode()
            pin = sha256(content).hexdigest()
            (self.folder / (pin + ".source")).write_bytes(content)
            row.update(mode="reviewed", original=pin)

    def save(self):
        sources = []
        for line in self.lines:
            data = raw(line)
            pin = sha256(data).hexdigest()
            (self.folder / (pin + ".json")).write_bytes(data)
            sources.append(pin)
        self.book["sources"] = sources
        data = raw(self.book)
        self.path.write_bytes(data)
        pin = sha256(data).hexdigest()
        self.env.setenv("FT_QUOTE_BOOK", str(self.path))
        self.env.setenv("FT_QUOTE_SHA256", pin)
        return {**deepcopy(self.book["sheet"]), "source": pin}

    def check(self, sheet=None, **args):
        with closing(sqlite3.connect(self.workspace / "workspace.sqlite")) as db:
            return quotes.verify(
                db,
                None,
                self.pid,
                1,
                args.get("task", task_hash(TASK)),
                args.get("scene", scene_key(SCOPE)),
                sheet or self.save(),
                args.get("now", self.now),
            )


@pytest.fixture
def pack(tmp_path, monkeypatch):
    # The pure checks need only workspace metadata and a revision.
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    pid = "9" * 32
    with closing(sqlite3.connect(workspace / "workspace.sqlite")) as db, db:
        db.execute("create table revision(pid text, v integer)")
        db.execute("create table desk_archive(pid text, archived integer)")
        db.execute("insert into revision values(?,1)", (pid,))
    return Bundle(tmp_path, workspace, pid, monkeypatch)


@pytest.fixture
def desk(client, pid, tmp_path, monkeypatch):
    return Bundle(tmp_path, client.workspace, pid, monkeypatch)


def test_readonly_quote_scope_and_sheet_cli(pack, capsys):
    sheet = pack.save()
    path = pack.folder / "scope.json"
    path.write_bytes(raw({"task": TASK, "scene": SCOPE}))
    args = [
        "--workspace",
        str(pack.workspace),
        "--project",
        pack.pid,
        "--revision",
        "1",
        "--input",
        str(path),
    ]
    assert quotes.main([*args, "--scope"]) == 0
    scope = json.loads(capsys.readouterr().out)
    assert scope == {k: pack.book[k] for k in ("project", "revision", "task", "scene")}
    assert quotes.main([*args, "--sheet-only"]) == 0
    assert json.loads(capsys.readouterr().out) == sheet
    assert quotes.main(args) == 0
    evidence = json.loads(capsys.readouterr().out)["source"]
    assert evidence == pack.check()
    assert evidence["mode"] == "fixture" and not evidence["independent_acceptance"]
    assert not evidence["dispatched"] and evidence["ledger"] == "not_configured"
    assert {r["provider"] for r in evidence["origins"]} == set(PROVIDERS)
    pack.path.write_bytes(raw({"tampered": True}))
    assert quotes.main(args) == 2
    response = capsys.readouterr()
    assert not response.out and str(path.parent) not in response.err
    assert "摘要" in response.err


@pytest.mark.parametrize(
    "field,value",
    [
        ("mode", "reviewed"),
        ("provider", "unknown"),
        ("provider", "minimax"),
        ("id", "plant_section"),
        ("model", "forged"),
        ("revision", "demo-2"),
        ("contract", "f" * 64),
        ("referenceSha256", "0" * 64),
        ("quantity", 1),
        ("unit", 1),
        ("total", 23),
        ("currency", "USD"),
        ("expires", 1),
        ("issued", 2**40),
        ("quantity", True),
    ],
)
def test_origin_does_not_match_frozen_sheet(pack, field, value):
    pack.lines[0][field] = value
    with pytest.raises(ValueError):
        pack.check()


def test_missing_provider_and_replayed_action(pack):
    line = pack.lines.pop()
    with pytest.raises(ValueError):
        pack.check()
    pack.lines.append(pack.lines[0])
    with pytest.raises(ValueError):
        pack.check()
    pack.lines[-1] = line
    assert pack.check()["mode"] == "fixture"


def test_sheet_clock_project_scene_and_pin(pack):
    sheet = pack.save()
    for field, value in [
        ("cap", 202),
        ("spent", 2),
        ("ref", "new"),
        ("expires", pack.now + 10),
        ("source", "0" * 64),
        ("source", "../control.json"),
        ("source", None),
    ]:
        with pytest.raises(ValueError):
            pack.check({**sheet, field: value})
    for mismatch in [
        {"scene": None},
        {"scene": "d" * 64},
        {"task": "f" * 64},
        {"now": pack.now + 600},
        {"now": pack.now - 1},
    ]:
        with pytest.raises(ValueError):
            pack.check(sheet, **mismatch)
    pack.book["revision"] = True
    with pytest.raises(ValueError):
        pack.check()
    pack.book["revision"] = 1
    pack.book["project"] = "f" * 32
    with pytest.raises(ValueError):
        pack.check()


def test_supervisor_pin_required_and_link_rejected(pack):
    sheet = pack.save()
    pack.env.delenv("FT_QUOTE_SHA256")
    with pytest.raises(ValueError):
        pack.check(sheet)
    pack.env.setenv("FT_QUOTE_SHA256", sheet["source"])
    link = pack.folder / "link"
    link.symlink_to(pack.path)
    pack.env.setenv("FT_QUOTE_BOOK", str(link))
    with pytest.raises(ValueError):
        pack.check(sheet)
    pack.env.setenv("FT_QUOTE_BOOK", str(pack.path))
    line = pack.folder / (pack.book["sources"][0] + ".json")
    elsewhere = pack.folder / "alternative.json"
    line.rename(elsewhere)
    line.symlink_to(elsewhere)
    with pytest.raises(ValueError):
        pack.check(sheet)


def test_wrong_sum_and_unapproved_adapter_change(pack):
    sheet = pack.save()
    pack.config["codex"]["port"] += 3
    pack.configpath.write_bytes(raw(pack.config))
    with pytest.raises(ValueError, match="本机设置"):
        pack.check(sheet)
    pack.add_art()
    assert pack.check()["issued"] == pack.now - 5
    pack.book["sheet"]["items"][0]["art"]["maxCents"] += 1
    with pytest.raises(ValueError):
        pack.check()


def test_local_originals_and_cross_vendor_reuse(pack):
    pack.originals()
    evidence = pack.check()
    assert evidence["mode"] == "reviewed" and not evidence["independent_acceptance"]
    assert "TEST ONLY" not in json.dumps(evidence)
    original = pack.lines[1]["original"]
    pack.lines[1]["original"] = pack.lines[0]["original"]
    with pytest.raises(ValueError, match="各自"):
        pack.check()
    pack.lines[1]["original"] = original
    (pack.folder / (original + ".source")).write_bytes(b"changed test source")
    with pytest.raises(ValueError, match="摘要"):
        pack.check()
    del pack.lines[1]["original"]
    with pytest.raises(ValueError):
        pack.check()


def test_single_supplier_cannot_masquerade_as_group(pack):
    pack.book["sheet"]["items"] = [{"id": ACTION, "unit": 11, "quantity": 2}]
    item = pack.lines[0]
    pack.lines = [item]
    with pytest.raises(ValueError):
        pack.check()
    for key in ("model", "revision", "contract", "referenceSha256"):
        del item[key]
    with pytest.raises(ValueError):
        pack.check()
    item["provider"] = "local-mesh"
    pack.env.delenv("FT_ART_CONFIG")
    assert pack.check()["origins"][0]["provider"] == "local-mesh"


def test_registration_and_drift(client, desk):
    pack = desk
    sheet = pack.save()
    submit = {"op": "quote", "task": TASK, "scene": SCOPE, "sheet": sheet, "epoch": 0}
    trial = post(client, pack.pid, "evidence", {**submit, "preview": True})
    assert trial["rules"]["epoch"] == 0
    event = post(client, pack.pid, "evidence", submit)["evidence"]
    assert event["sheet"]["source"] == pack.check(sheet)
    assert event["sheet"]["costs"][ACTION]["total"] == 66
    assert "example-codex" not in json.dumps(event["sheet"]["source"])
    with closing(sqlite3.connect(pack.workspace / "workspace.sqlite")) as db:
        quotes.recheck(db, None, pack.pid, event, pack.now)
        event["sheet"]["costs"][ACTION]["unit"] = 1
        with pytest.raises(ValueError):
            quotes.recheck(db, None, pack.pid, event, pack.now)
    line = pack.folder / (pack.book["sources"][0] + ".json")
    line.write_bytes(b"test file changed")
    post(client, pack.pid, "evidence", {**submit, "epoch": 1}, 422)
    assert preferences(client, pack.pid)["epoch"] == 1
    state = post(
        client,
        pack.pid,
        "plan",
        {"task": TASK, "scene": SCOPE, "manual": [ACTION], "demo": True},
    )
    assert state["status"] == "blocked"


def test_project_ledger_rechecks_and_reference_rights(pack):
    from frametrace.studio_ops.v102 import prepare

    with closing(sqlite3.connect(pack.workspace / "workspace.sqlite")) as db, db:
        schema(db)
        db.execute("insert into ft8_limit values(?,200,3)", (pack.pid,))
        db.execute(
            "insert into ft8_cost values(?,1,'receipt','已结算',0,4,'test-only')",
            (pack.pid,),
        )
        db.commit()
        assert pack.check()["ledger"] == "matched"
        for query in [
            "update ft8_cost set paid=5 where pid=?",
            "update ft8_limit set cap=199 where pid=?",
            "update ft8_limit set slots=2 where pid=?",
            "update ft8_cost set state='争议冻结' where pid=?",
        ]:
            before = db.execute(
                "select cap,slots from ft8_limit where pid=?", (pack.pid,)
            ).fetchone()
            db.execute(query, (pack.pid,))
            db.commit()
            with pytest.raises(ValueError):
                pack.check()
            db.execute(
                "update ft8_limit set cap=?,slots=? where pid=?", (*before, pack.pid)
            )
            db.execute(
                "update ft8_cost set state='已结算', paid=4 where pid=?", (pack.pid,)
            )
            db.commit()
        prepare(db)
        digest = "b" * 64
        pack.scene.brief["referenceSha256"] = digest
        pack.add_art()
        with pytest.raises(ValueError):
            pack.check()
        db.execute(
            "insert into rights_log(sha,scope,until,pid) values(?,'仅内部','2099-01-01',?)",
            (digest, pack.pid),
        )
        db.commit()
        assert pack.check()["ledger"] == "matched"
        db.execute(
            "insert into rights_log(sha,scope,until,pid) values(?,'撤回','',?)",
            (digest, pack.pid),
        )
        db.commit()
        with pytest.raises(ValueError, match="许可"):
            pack.check()


def test_three_way_plan_requires_equal_ceilings(pack):
    pack.config["seedream"]["maxCents"] = 9
    pack.configpath.write_bytes(raw(pack.config))
    pack.add_art()
    with pytest.raises(ValueError, match="上限必须相同"):
        pack.check()


def test_distinct_vendor_prices_same_ceiling(pack):
    for unit, line in zip((6, 7, 11), pack.lines, strict=True):
        line.update(unit=unit, total=2 * unit)
    source = pack.check()
    assert source["quoted"] == {ACTION: 48}
    assert {r["ceiling"] for r in source["origins"]} == {11}
    assert [r["unit"] for r in source["origins"]] == [6, 7, 11]
    pack.lines[0].update(unit=12, total=24)
    with pytest.raises(ValueError, match="上限"):
        pack.check()


def test_reprice_avoids_silent_downgrade_and_rechecks_actual_sources(client, desk):
    task = {"task": TASK, "scene": SCOPE}
    order = {**task, "manual": [ACTION], "inputs": {ACTION: example(ACTION)}}
    edit(
        client, desk.pid, 0, [{**task, "op": "avoid", "reason": "budget", "id": ACTION}]
    )
    trial = {**task, "op": "quote", "sheet": desk.save(), "epoch": 1}
    post(client, desk.pid, "evidence", trial)
    assert post(client, desk.pid, "plan", order)["status"] == "blocked"
    for unit, line in zip((6, 7, 11), desk.lines, strict=True):
        line.update(unit=unit, total=unit * 2)
    desk.originals()
    sheet = desk.save()
    post(client, desk.pid, "evidence", {**trial, "epoch": 2, "sheet": sheet})
    decision = post(client, desk.pid, "plan", order)
    assert decision["decision"]["recovered"] == [1]
    assert decision["decision"]["total"] == 66
    assert decision["decision"]["quote"]["sheet"]["source"]["quoted"] == {ACTION: 48}
    assert decision["status"] == "matched"
    del sheet["source"]
    post(client, desk.pid, "evidence", {**trial, "epoch": 3, "sheet": sheet}, 422)
    original = desk.lines[2]["original"]
    (desk.folder / (original + ".source")).unlink()
    assert post(client, desk.pid, "plan", order)["status"] == "blocked"
    assert preferences(client, desk.pid)["epoch"] == 3


def test_no_cross_project_scope_reuse_or_raw_path(pack):
    sheet = pack.save()
    with closing(sqlite3.connect(pack.workspace / "workspace.sqlite")) as db, db:
        other = "7" * 32
        db.execute("insert into revision values(?,1)", (other,))
        args = [db, None, other, 1, task_hash(TASK), scene_key(SCOPE), sheet, pack.now]
        with pytest.raises(ValueError, match="当前工程"):
            quotes.verify(*args)
        args[1] = pack.folder
        args[2] = pack.pid
        with pytest.raises(ValueError, match="工作区"):
            quotes.verify(*args)
        db.execute("insert into revision values(?,2)", (pack.pid,))
        args[1] = None
        with pytest.raises(ValueError, match="更新"):
            quotes.verify(*args)


def test_current_sheet_only_reads_the_supervisor_pin(pack):
    sheet = pack.save()
    with closing(sqlite3.connect(pack.workspace / "workspace.sqlite")) as db:
        args = (db, None, pack.pid, 1, task_hash(TASK), scene_key(SCOPE), pack.now)
        assert quotes.current_sheet(*args) == sheet
        assert db.total_changes == 0
        pack.env.delenv("FT_QUOTE_SHA256")
        with pytest.raises(ValueError, match="未配置"):
            quotes.current_sheet(*args)
        pack.env.setenv("FT_QUOTE_SHA256", "0" * 64)
        with pytest.raises(ValueError, match="摘要"):
            quotes.current_sheet(*args)


def test_supervisor_sheet_read_is_preview_only_and_never_accepts_a_path(client, desk):
    expected = desk.save()
    req = {
        "task": TASK,
        "op": "quote",
        "scene": SCOPE,
        "epoch": 0,
        "preview": True,
        "current": True,
    }
    result = post(client, desk.pid, "evidence", req)
    assert result["sheet"] == expected
    assert result["rules"]["epoch"] == 0 and not result["dispatched"]
    assert not result["independent_acceptance"]
    assert str(desk.folder) not in json.dumps(result)
    for override in [
        {"preview": False},
        {"op": "qc"},
        {"sheet": expected},
        {"current": "control.json"},
        {"current": 1},
        {"scene": {**SCOPE, "user": "other-user"}},
        {"path": "control.json"},
    ]:
        post(client, desk.pid, "evidence", {**req, **override}, 422)
    desk.env.delenv("FT_QUOTE_BOOK")
    post(client, desk.pid, "evidence", req, 422)
    assert preferences(client, desk.pid)["epoch"] == 0


def test_sub_fen_prices_preserve_original_precision(pack):
    line = next(r for r in pack.lines if r["provider"] == "minimax")
    del line["unit"], line["total"]
    line.update(unit_yuan="0.025", total_yuan="0.05")
    source = pack.check()
    assert source["quoted_yuan"] == {ACTION: "0.49"}
    assert ACTION not in source["quoted"]
    assert (
        next(r for r in source["origins"] if r["provider"] == "minimax")["unit_yuan"]
        == "0.025"
    )
    for invalid in (
        {"total_yuan": "0.06"},
        {"unit_yuan": 0.025},
        {"unit_yuan": "1e-2"},
        {"unit_yuan": "0.0250000"},
        {"unit_yuan": "0.110001", "total_yuan": "0.220002"},
        {"unit": 2},
    ):
        before = line.copy()
        line.update(invalid)
        with pytest.raises(ValueError):
            pack.check()
        line.clear()
        line.update(before)


def test_new_event_cannot_recycle_an_already_rejected_quote(client, desk):
    task = {"task": TASK, "scene": SCOPE}
    order = {**task, "manual": [ACTION], "inputs": {ACTION: example(ACTION)}}
    desk.originals()

    def register(epoch):
        post(
            client,
            desk.pid,
            "evidence",
            {**task, "op": "quote", "sheet": desk.save(), "epoch": epoch},
        )
        return post(client, desk.pid, "plan", order)

    assert register(0)["status"] == "matched"
    edit(
        client, desk.pid, 1, [{**task, "op": "avoid", "id": ACTION, "reason": "budget"}]
    )
    assert register(2)["status"] == "blocked"
    # A new line reference, cheaper transcription or undoing the old
    # quotation must not turn the same originals into a fresh offer.
    edit(client, desk.pid, 3, [{"op": "undo", "ref": 1}, {"op": "undo", "ref": 3}])
    desk.book["sheet"]["ref"] = "NEW-REF"
    desk.lines[0].update(unit=7, total=14)
    assert register(5)["status"] == "blocked"
    content = b"TEST ONLY. Revised vendor price"
    pin = sha256(content).hexdigest()
    (desk.folder / (pin + ".source")).write_bytes(content)
    desk.lines[0].update(original=pin)
    updated = register(6)
    assert updated["status"] == "matched"
    assert updated["decision"]["recovered"] == [2]


def test_reference_requires_current_rights_for_all_ancestors(pack):
    from frametrace.studio_ops.v102 import prepare

    with closing(sqlite3.connect(pack.workspace / "workspace.sqlite")) as db:
        prepare(db)
        ref, asset, source = ("a" * 64, "b" * 64, "c" * 64)
        pack.scene.brief["referenceSha256"] = ref
        pack.add_art()
        db.execute("create table if not exists art_sources(pid,asset,source)")
        db.executemany(
            "insert into art_sources(pid,asset,source) values(?,?,?)",
            [(pack.pid, ref, asset), (pack.pid, asset, source)],
        )

        def rights(key, scope):
            db.execute(
                "insert into rights_log(sha,scope,until,pid) values(?,?,'2099-01-01',?)",
                (key, scope, pack.pid),
            )
            db.commit()

        for key in (ref, asset, source):
            rights(key, "仅内部")
        pack.check()
        rights(source, "撤回")
        with pytest.raises(ValueError, match="许可"):
            pack.check()
