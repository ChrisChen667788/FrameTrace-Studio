"""Independent local R1 drafts. All material here is synthetic."""

import hashlib
import json
import socket
from contextlib import closing

import pytest

from frametrace.delivery_next import neutral
from frametrace.projects import extract, sample
from frametrace.store import Store

MARK = "OLD_CLIENT"


@pytest.fixture
def origin(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("unexpected network or render")

    monkeypatch.setattr(socket, "socket", forbidden)
    monkeypatch.setattr(Store, "submit", forbidden)
    root = tmp_path / "source #1"
    model = extract(MARK, [MARK + "原文甲。" + MARK + "原文乙。"])
    model.theme = "paper"
    left, right = model.shots
    left.text = MARK + "步骤一，步骤二"
    left.motion = "steps"
    left.caption = left.note = left.source = MARK
    right.locked = True
    right.origin = "f" * 32 + ":R7:S01"
    right.lexicon = {MARK: "示例"}
    right.asset = hashlib.sha256(MARK.encode()).hexdigest() + ".mp4"
    right.in_frame = 9
    with closing(Store(root, seed_samples=False)) as db:
        pid = db.create(model)
        assets = root / pid / "assets"
        assets.mkdir(parents=True)
        (assets / right.asset).write_bytes(MARK.encode())
        left.window = 102
        db.save(pid, 1, model, "改动")
        left.window = 264
        db.save(pid, 2, model, "又一版")
        with db.tx() as conn:
            conn.execute("insert into build(pid,v,status) values(?,3,'queued')", (pid,))
            conn.execute(
                "insert into desk_notes(pid,v,type,data) values(?,2,'review',?)",
                (pid, MARK),
            )
    return root, pid


@pytest.fixture
def blank(origin, tmp_path):
    source, form = tmp_path / "template", tmp_path / "empty"
    pin = neutral.export(*origin, 2, source)["template_sha256"]
    neutral.prepare(source, pin, form)
    return source, pin, form / "materials.json"


def write_form(blank, file, title):
    data = json.loads(blank.read_bytes())
    data["title"] = title
    for slot in data["shots"]:
        slot.update(
            title=title,
            source="新出处",
            quote="第一段，第二段",
            text="第一段，第二段",
            narration="第一段，第二段",
        )
    file.write_text(json.dumps(data, ensure_ascii=False))
    return file


def test_revision_selected_without_store_startup_or_hidden_fields(origin, tmp_path):
    root, pid = origin
    files = {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}
    dst = tmp_path / "template"
    note = neutral.export(root, pid, 2, dst)
    assert not note["approval_transferred"] and not note["independent_acceptance"]
    assert note["needs_input"] and not note["dispatched"]
    item = neutral.inspect(dst, note["template_sha256"])
    assert item == {
        "schema": "ft-neutral/1",
        "theme": "paper",
        "slots": [
            {"motion": "steps", "window": 102, "lead": 5, "tail": 5, "wpm": 195},
            {"motion": "auto", "window": 0, "lead": 5, "tail": 5, "wpm": 195},
        ],
    }
    assert {p: p.read_bytes() for p in root.rglob("*") if p.is_file()} == files
    assert list(dst.iterdir()) == [dst / "template.json"]


def test_batch_creates_independent_local_workspaces_without_media_or_lineage(
    origin, blank, tmp_path
):
    _, old_id = origin
    source, pin, sheet = blank
    output = tmp_path / "drafts"
    forms = [write_form(sheet, tmp_path / f"{i}.json", f"NEW_{i}") for i in range(2)]
    result = neutral.draft(source, pin, forms, output)
    assert len({d["pid"] for d in result["drafts"]}) == 2
    for i, entry in enumerate(result["drafts"]):
        pid = entry["pid"]
        where = output / entry["workspace"]
        assert list(where.iterdir()) == [where / "workspace.sqlite"]
        raw = (where / "workspace.sqlite").read_bytes()
        for marker in (
            MARK,
            old_id,
            "f" * 32,
            "NEW_" + str(1 - i),
            hashlib.sha256(MARK.encode()).hexdigest(),
        ):
            assert marker.encode() not in raw
        with closing(Store(where, seed_samples=False)) as db:
            assert len(db.listing()) == 1
            assert db.view(pid)["status"] == "draft"
            rev, film = db.read(pid)
            assert rev == 1 and film.title == "NEW_" + str(i)
            assert film.shots[0].motion == "steps" and film.shots[0].window == 102
            assert not film.voice and not film.heat
            for s in film.shots:
                assert s.source == "新出处" and s.quote == "第一段，第二段"
                assert not any(
                    (
                        s.asset,
                        s.origin,
                        s.in_frame,
                        s.lexicon,
                        s.locked,
                        s.caption,
                        s.note,
                    )
                )
            with db.tx() as conn:
                assert (
                    conn.execute("select count(*) from desk_notes").fetchone()[0] == 0
                )
                assert (
                    conn.execute(
                        "select count(*) from ft86_node where kind='line'"
                    ).fetchone()[0]
                    == 2
                )


@pytest.mark.parametrize(
    "mutation",
    [
        "extra",
        "embedded",
        "approval",
        "dupe",
        "motion",
        "timing",
        "more",
        "missing",
        "blank",
        "wrong_pin",
    ],
)
def test_reject_mutated_templates_even_with_new_checksum(blank, tmp_path, mutation):
    source, _, _ = blank
    path = source / "template.json"
    obj = json.loads(path.read_bytes())
    slots = obj["slots"]
    if mutation == "extra":
        obj["source"] = MARK
    if mutation == "embedded":
        slots[1]["lexicon"] = {MARK: MARK}
    if mutation == "approval":
        obj["approved"] = True
    if mutation == "motion":
        slots[0]["motion"] = MARK
    if mutation == "timing":
        slots[0]["tail"] = True
    if mutation == "more":
        obj["slots"] = slots * 13
    if mutation == "missing":
        del slots[1]["lead"]
    if mutation == "blank":
        slots.clear()
    text = json.dumps(obj)
    if mutation == "dupe":
        text = '{"theme":"OLD_CLIENT",' + text[1:]
    path.write_text(text)
    pin = hashlib.sha256(path.read_bytes()).hexdigest()
    if mutation == "wrong_pin":
        pin = "0" * 64
    with pytest.raises(ValueError) as error:
        neutral.prepare(source, pin, tmp_path / "blocked")
    assert MARK not in str(error.value)
    assert not (tmp_path / "blocked").exists()


@pytest.mark.parametrize(
    "mutation",
    ["private", "locked", "extra", "empty", "stale", "short", "bad_steps", "no_title"],
)
def test_invalid_second_material_prevents_partial_batch(blank, tmp_path, mutation):
    source, pin, sheet = blank
    first = write_form(sheet, tmp_path / "first.json", "第一课")
    data = json.loads(first.read_bytes())
    shots = data["shots"]
    if mutation == "private":
        shots[0]["origin"] = MARK
    if mutation == "locked":
        shots[0]["locked"] = True
    if mutation == "extra":
        data["approval"] = MARK
    if mutation == "empty":
        shots[1]["quote"] = " "
    if mutation == "stale":
        data["template_sha256"] = "0" * 64
    if mutation == "short":
        shots.pop()
    if mutation == "bad_steps":
        shots[0]["text"] = MARK
    if mutation == "no_title":
        data["title"] = ""
    second = tmp_path / "second.json"
    second.write_text(json.dumps(data))
    with pytest.raises(ValueError) as error:
        neutral.draft(source, pin, [first, second], tmp_path / "blocked")
    assert MARK not in str(error.value)
    assert not (tmp_path / "blocked").exists()


def test_fail_closed_on_wrong_source_or_uncommitted_db(origin, tmp_path):
    root, pid = origin
    with closing(Store(root, seed_samples=False)) as db:
        cad = db.create(sample("flange"))
    dest = tmp_path / "blocked"
    for key, v in [(pid, 4), (cad, 1), (pid, True), ("unknown", 1)]:
        with pytest.raises(ValueError):
            neutral.export(root, key, v, dest)
    (root / "workspace.sqlite-wal").touch()
    with pytest.raises(ValueError):
        neutral.export(root, pid, 1, dest)
    assert not dest.exists()


def test_no_link_import_or_writes_into_existing_source(origin, blank, tmp_path):
    source, pin, sheet = blank
    root, pid = origin
    with pytest.raises(ValueError):
        neutral.export(root, pid, 2, root / "private")
    with pytest.raises(ValueError):
        neutral.prepare(source, pin, sheet.parent)
    with pytest.raises(ValueError):
        neutral.prepare(source, pin, source / "private")
    (source / ".extra").write_bytes(MARK.encode())
    with pytest.raises(ValueError):
        neutral.inspect(source, pin)
    (source / ".extra").unlink()
    (source / "template.json").rename(tmp_path / "copy.json")
    (source / "template.json").symlink_to(tmp_path / "copy.json")
    with pytest.raises(ValueError):
        neutral.inspect(source, pin)


def test_second_store_error_rolls_back_whole_batch(blank, tmp_path, monkeypatch):
    source, pin, sheet = blank
    first = write_form(sheet, tmp_path / "first.json", "甲")
    second = write_form(sheet, tmp_path / "second.json", "乙")
    original = Store.create

    def fail(db, project):
        if project.title == "乙":
            raise OSError("full")
        return original(db, project)

    monkeypatch.setattr(Store, "create", fail)
    before = set(tmp_path.iterdir())
    with pytest.raises(OSError):
        neutral.draft(source, pin, [first, second], tmp_path / "blocked")
    assert set(tmp_path.iterdir()) == before


def test_prepare_forces_empty_materials_without_source_annotations(blank, tmp_path):
    source, pin, sheet = blank
    obj = json.loads(sheet.read_bytes())
    assert obj == {
        "schema": "ft-new-materials/1",
        "template_sha256": pin,
        "title": "",
        "shots": [{"title": "", "source": "", "quote": "", "text": "", "narration": ""}]
        * 2,
    }
    with pytest.raises(ValueError):
        neutral.draft(source, pin, [sheet], tmp_path / "blocked")
    assert not (tmp_path / "blocked").exists()


def test_template_replaced_while_building_rolls_back(blank, tmp_path, monkeypatch):
    source, pin, sheet = blank
    materials = write_form(sheet, tmp_path / "filled.json", "新稿")
    original = Store.create

    def replace(store, project):
        result = original(store, project)
        (source / "template.json").write_text("{}")
        return result

    monkeypatch.setattr(Store, "create", replace)
    with pytest.raises(ValueError, match="摘要"):
        neutral.draft(source, pin, [materials], tmp_path / "blocked")
    assert not (tmp_path / "blocked").exists()


def test_oversize_batch_and_malformed_materials_leave_no_partial_output(
    blank, tmp_path
):
    source, pin, sheet = blank
    form = write_form(sheet, tmp_path / "filled.json", "片名")
    raw = form.read_text()
    alias = tmp_path / "alias.json"
    alias.symlink_to(form)
    for batch in ([], [form] * 25, [alias]):
        with pytest.raises(ValueError):
            neutral.draft(source, pin, batch, tmp_path / "blocked")
    for content in ('{"title":"OLD_CLIENT",' + raw[1:], " " * neutral.LIMIT + raw):
        form.write_text(content)
        with pytest.raises(ValueError):
            neutral.draft(source, pin, [form], tmp_path / "blocked")
    assert not (tmp_path / "blocked").exists()


def test_same_structure_other_source_has_identical_template_bytes(origin, tmp_path):
    root, pid = origin
    first = tmp_path / "first"
    second = tmp_path / "second"
    a = neutral.export(root, pid, 2, first)
    replacement = extract("其他工程", ["准备，开始。完成。"])
    replacement.theme = "paper"
    replacement.shots[0].motion = "steps"
    replacement.shots[0].window = 102
    with closing(Store(tmp_path / "different", seed_samples=False)) as db:
        other_id = db.create(replacement)
    b = neutral.export(tmp_path / "different", other_id, 1, second)
    assert a == b
    assert (first / "template.json").read_bytes() == (
        second / "template.json"
    ).read_bytes()
