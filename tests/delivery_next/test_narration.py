"""Internal voice editing, with synthetic bytes and disposable ledger entries."""

import json
import zipfile
from datetime import date, timedelta

import pytest

from frametrace.delivery_next import narration as n
from frametrace.handoff import Dossier, Review
from frametrace.projects import extract
from frametrace.store import Store
from frametrace.studio_ops.v102 import prepare

TODAY = date.today()


def rewrite(path, contents):
    with zipfile.ZipFile(path, "w") as archive:
        for k, v in contents.items():
            archive.writestr(k, v)
        archive.writestr(
            "sha256.json", json.dumps({k: n.sha(v) for k, v in contents.items()})
        )


@pytest.fixture
def sample(tmp_path):
    lab = tmp_path / "private"
    store = Store(lab, seed_samples=False)
    p = extract("DO_NOT_COPY", ["进水。出水。"])
    pid = store.create(p)
    folder = lab / pid / "1"
    folder.mkdir(parents=True)
    raw = bytearray(2 * 144 * n.SAMPLES)
    raw[0] = 3
    raw[-2] = 7
    master = n._wav(raw)
    film = b"local-fixture"
    h = n.sha(master)
    cuts = [
        {"id": s.id, "frames": 72, "start_frame": i * 72, "end_frame": i * 72 + 72}
        for i, s in enumerate(p.shots)
    ]
    report = {
        "audio": True,
        "sha256": n.sha(film),
        "fps": 24,
        "frames": 144,
        "shots": cuts,
        "master": {"rate": 48000, "samples": 288000, "channels": 1, "sha256": h},
    }
    parts = {
        "project.json": p.model_dump_json().encode(),
        "movie.mp4": film,
        "narration.wav": master,
        "quality.json": json.dumps(report).encode(),
    }
    rewrite(folder / "bundle.zip", parts)
    (folder / "movie.mp4").write_bytes(film)
    with store.tx() as db:
        db.execute(
            "insert into build(pid,v,status,report) values(?,1,'ready',?)",
            (pid, json.dumps(report)),
        )
        d = Dossier(store, db, pid, 1)
        d.approve(
            Review(
                reviewer="fixture",
                audience="internal",
                until=TODAY + timedelta(days=3),
                media=True,
                rights=True,
                technical=True,
                sequence=d.sequence,
                artifact=d.artifact,
            )
        )
        rid = Dossier(store, db, pid, 1).review["id"]
        prepare(db)
        db.execute(
            "insert into rights_log(sha,scope,until,proof,pid) values(?,?,?,?,?)",
            (h, "仅内部", TODAY.isoformat(), "controlled test", pid),
        )
    try:
        yield store, (lab, pid, 1, rid, tmp_path / "portable"), parts
    finally:
        store.close()


def test_same_project_preserves_master_and_reversible_boundaries(sample):
    _, args, parts = sample
    out = args[-1]
    saved = n.export(*args)
    assert saved["live_rights_checked"] and not saved["customer_approved"]
    target = out.rename(out.with_name("recipient"))
    assert n.verify(target, saved["timeline_sha256"]) == dict(
        saved, live_rights_checked=False
    )
    assert saved["until"] == TODAY.isoformat() and saved["samples"] == 288000
    assert (target / "narration.wav").read_bytes() == parts["narration.wav"]
    assert (target / "S01.wav").read_bytes()[44:] + (target / "S02.wav").read_bytes()[
        44:
    ] == parts["narration.wav"][44:]
    assert "DO_NOT_COPY" not in (target / "timeline.json").read_text()
    with pytest.raises(ValueError):
        n.verify(target, "0" * 64)


@pytest.mark.parametrize(
    "change",
    ["expired", "revoke", "empty", "another", "unknown", "review", "new", "occupied"],
)
def test_current_authority_or_no_output(sample, change):
    store, args, _ = sample
    _, pid, _, _, out = args
    with store.tx() as db:
        if change == "expired":
            db.execute("update rights_log set until='2001-01-01'")
        if change == "revoke":
            db.execute("update rights_log set scope='撤回'")
        if change == "empty":
            db.execute("update rights_log set proof=''")
        if change == "another":
            db.execute("update rights_log set pid='different'")
        if change == "unknown":
            db.execute("delete from rights_log")
        if change == "review":
            Dossier(store, db, pid, 1).append("revoke", {})
        if change == "new":
            db.execute(
                "insert into revision(pid,v,body,reason) select pid,2,body,'next' from revision"
            )
        if change == "occupied":
            out.write_text("keep")
    with pytest.raises(ValueError):
        n.export(*args)
    if change == "occupied":
        assert out.read_text() == "keep"
    else:
        assert not out.exists()


@pytest.mark.parametrize(
    "change", ["movie", "quality", "shift", "drop", "header", "project", "missing"]
)
def test_repack_does_not_change_the_original_record(sample, change):
    _, args, parts = sample
    audio = parts["narration.wav"]
    if change == "movie":
        parts["movie.mp4"] = b"wrong movie"
    if change == "quality":
        report = json.loads(parts["quality.json"])
        report["shots"].reverse()
        parts["quality.json"] = json.dumps(report).encode()
    if change == "shift":
        parts["narration.wav"] = n._wav(audio[46:] + audio[44:46])
    if change == "drop":
        parts["narration.wav"] = n._wav(audio[44:-2])
    if change == "header":
        parts["narration.wav"] = b"JUNK" + audio[4:]
    if change == "project":
        parts["project.json"] = parts["project.json"].replace(
            b"DO_NOT_COPY", b"different"
        )
    if change == "missing":
        del parts["narration.wav"]
    rewrite(args[0] / args[1] / "1" / "bundle.zip", parts)
    with pytest.raises(ValueError):
        n.export(*args)
    assert not args[-1].exists()


@pytest.mark.parametrize(
    "change",
    [
        "extra",
        "link",
        "same",
        "trim",
        "shift",
        "gap",
        "overlap",
        "duplicate",
        "expired",
        "missing",
    ],
)
def test_empty_environment_recheck_rejects_interchange_errors(sample, change):
    _, args, _ = sample
    dst = args[-1]
    expected = n.export(*args)["timeline_sha256"]
    one, two = dst / "S01.wav", dst / "S02.wav"
    if change == "extra":
        (dst / "hidden").touch()
    if change == "link":
        old = one.rename(dst.parent / "track")
        one.symlink_to(old)
    if change == "same":
        two.write_bytes(one.read_bytes())
    if change == "trim":
        two.write_bytes(two.read_bytes()[:-2])
    if change == "missing":
        two.unlink()
    if change in {"shift", "gap", "overlap", "duplicate", "expired"}:
        path = dst / "timeline.json"
        data = json.loads(path.read_bytes())
        row = data["shots"][1]
        if change == "shift":
            row["start_sample"] += 1
        if change == "gap":
            row["start_frame"] += 1
        if change == "overlap":
            row["start_frame"] -= 1
        if change == "duplicate":
            row["id"] = "S01"
        if change == "expired":
            data["until"] = "2000-01-01"
        path.write_text(json.dumps(data))
        expected = n.sha(path.read_bytes())
    with pytest.raises(ValueError):
        n.verify(dst, expected)


def test_late_write_cannot_leave_partial_output(sample, monkeypatch):
    _, args, _ = sample

    def fail(*a, **kw):
        raise OSError("no space")

    monkeypatch.setattr(n, "emit", fail)
    with pytest.raises(OSError):
        n.export(*args)
    assert not args[-1].exists()


def test_bound_identity_and_closed_schema(sample):
    _, args, _ = sample
    out = args[-1]
    pin = n.export(*args)["timeline_sha256"]
    assert n.verify(out, pin, args[1], 1)["samples"] == 288000
    for project, revision in [("f" * 32, 1), (args[1], 2), (args[1], True)]:
        with pytest.raises(ValueError):
            n.verify(out, pin, project, revision)
    path = out / "timeline.json"
    saved = json.loads(path.read_bytes())
    for change in [
        {"customer": "old"},
        {"review": True},
        {"revision": 0},
        {"movie": ""},
        {"package": "???"},
        {"project": "x"},
    ]:
        path.write_text(json.dumps(saved | change))
        with pytest.raises(ValueError):
            n.verify(out, n.sha(path.read_bytes()))


def test_offline_period_honours_shorter_source_lifetime(sample):
    store, args, parts = sample
    with store.tx() as db:
        db.execute(
            "update rights_log set until=?", ((TODAY + timedelta(days=10)).isoformat(),)
        )
        db.execute(
            "insert into rights_log(sha,scope,until,proof,pid) values(?,?,?,?,?)",
            (
                n.sha(parts["movie.mp4"]),
                "仅内部",
                TODAY.isoformat(),
                "short-term",
                args[1],
            ),
        )
    assert n.export(*args)["until"] == TODAY.isoformat()


def test_revocation_during_staging_survives_and_blocks_export(sample, monkeypatch):
    store, args, _ = sample
    saved = n.emit

    def change(*a):
        saved(*a)
        with store.tx() as db:
            db.execute("update rights_log set scope='撤回'")

    monkeypatch.setattr(n, "emit", change)
    with pytest.raises(ValueError, match="不可下载"):
        n.export(*args)
    assert not args[-1].exists()
    with store.tx() as db:
        assert db.execute("select scope from rights_log").fetchone()[0] == "撤回"


def test_direct_mode_reads_renderer_output_above_upload_limit(sample, monkeypatch):
    _, args, parts = sample
    folder = args[0] / args[1] / "1"
    for name in ("quality.json", "narration.wav", "project.json"):
        (folder / name).write_bytes(parts[name])
    monkeypatch.setattr(n, "UPPER", 1024)
    with pytest.raises(ValueError):
        n.export(*args)
    result = n.export(*args, direct=True)
    assert n.verify(args[-1], result["timeline_sha256"])["master"] == n.sha(
        parts["narration.wav"]
    )
    (folder / "narration.wav").write_bytes(parts["narration.wav"][:-1])
    with pytest.raises(ValueError):
        n.export(*args[:-1], args[-1].with_name("other"), direct=True)
