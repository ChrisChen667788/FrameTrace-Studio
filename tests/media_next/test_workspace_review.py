"""Exercise the real local build and review routes in disposable workspaces."""

import json
import shutil
import subprocess
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.media_next import local
from frametrace.projects import extract
from frametrace.store import Store
from frametrace.studio_ops.v102 import prepare

SCAN = {"motion": True, "near_freeze": {"min_frames": 4, "tolerance": 2}}


@pytest.fixture(scope="module")
def build(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("render"), build_samples=False)
    try:
        project = extract("质检回归", ["首镜内容。\n第二镜。"])
        project.voice = False
        pid = store.create(project)
        store.submit(pid, 1).result(timeout=120)
        view = store.view(pid)
        assert view["status"] == "ready" and view["error"] is None, view["error"]
        return store.root, pid
    finally:
        store.close()


@pytest.fixture
def desk(build, tmp_path):
    src, pid = build
    root = shutil.copytree(src, tmp_path / "desk")
    store = Store(root, build_samples=False)
    try:
        with TestClient(create_app(root), headers={"x-frametrace": "local"}) as http:
            yield SimpleNamespace(
                pid=pid,
                store=store,
                http=http,
                url=f"/api/review/{pid}/1",
                folder=root / pid / "1",
                report=store.view(pid)["report"],
            )
    finally:
        store.close()


def post(d, body=SCAN):
    return d.http.post(d.url + "/68/master", json=body)


def receipt(d):
    text = json.dumps(d.report)
    with d.store.tx() as db:
        db.execute("update build set report=? where pid=?", (text, d.pid))
    (d.folder / "quality.json").write_text(text, encoding="utf-8")


def test_current_build_read_only(desk):
    def files():
        return {p.name: local.sha(p) for p in desk.folder.iterdir() if p.is_file()}

    before = files()
    reply = post(desk).raise_for_status().json()
    assert files() == before
    assert reply["source_sha256"] == before["movie.mp4"] == desk.report["sha256"]
    assert reply["independent_acceptance"] is False
    assert reply["state"] == "review" and not reply["pages"]
    video = reply["video"]
    assert video["near_freeze_checked"] and video["coverage_complete"]
    assert video["decoded"] == desk.report["frames"]
    assert [s["start"] for s in video["shots"]] == [
        s["start_frame"] for s in desk.report["shots"]
    ]


def test_black_fixture_binds_pins_to_master(desk):
    # Intentionally replace only this isolated copy with a known diagnostic signal.
    r = desk.report
    movie = desk.folder / "movie.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"color=black:s={r['width']}x{r['height']}:r={r['fps']}",
            "-frames:v",
            str(r["frames"]),
            "-c:v",
            "libx264",
            "-threads",
            "2",
            str(movie),
        ],
        check=True,
        timeout=60,
    )
    r["sha256"] = local.sha(movie)
    receipt(desk)
    reply = post(desk, {"motion": False}).raise_for_status().json()
    assert reply["state"] == "blocked" and reply["issues"] == ["black"]
    assert reply["video"]["flagged_frames"] == r["frames"]
    assert reply["page_count"] == 1
    page = reply["pages"][0]
    route = desk.url + "/95"
    result = desk.http.post(route, json=page).raise_for_status().json()["result"]
    assert result["media_binding"] == {"sha256": r["sha256"], "frames": r["frames"]}
    assert [m["frame"] for m in result["markers"]] == [
        0,
        r["shots"][0]["end_frame"] - 1,
        r["shots"][1]["start_frame"],
        r["frames"] - 1,
    ]
    page["media_binding"]["sha256"] = "0" * 64
    assert desk.http.post(route, json=page).status_code == 422


def test_local_only_and_no_caller_supplied_paths_or_cuts(desk):
    assert (
        desk.http.post(
            desk.url + "/68/master", json=SCAN, headers={"x-frametrace": ""}
        ).status_code
        == 403
    )
    for body in (
        {},
        {"motion": 1},
        {**SCAN, "motion": False},
        {**SCAN, "path": "movie.mp4"},
        {**SCAN, "cuts": [0]},
        {**SCAN, "near_freeze": {"min_frames": 2, "tolerance": 1}},
        {**SCAN, "near_freeze": {"min_frames": 3, "tolerance": 33}},
    ):
        assert post(desk, body).status_code == 422


def test_not_ready_or_archived(desk):
    with desk.store.tx() as db:
        db.execute("update build set status='running' where pid=?", (desk.pid,))
    assert post(desk).status_code == 422
    with desk.store.tx() as db:
        db.execute(
            "update build set status='ready', error='failed' where pid=?", (desk.pid,)
        )
    assert post(desk).status_code == 422
    with desk.store.tx() as db:
        db.execute("update build set error=null where pid=?", (desk.pid,))
        db.execute("insert into desk_archive values(?,1)", (desk.pid,))
    assert post(desk).status_code == 422


def deny(d, sha, scope="撤回"):
    with d.store.tx() as db:
        prepare(db)
        db.execute(
            "insert into rights_log(sha,scope,until,pid) values(?,?,?,?)",
            (sha, scope, "2000-01-01", d.pid),
        )


def test_expired_transitive_source_in_cycle(desk, monkeypatch):
    monkeypatch.setattr(
        local, "streams", lambda *_: pytest.fail("must check rights before probing")
    )
    shot = desk.report["shots"][0]["sha256"]
    a, b = "a" * 64, "b" * 64
    with desk.store.tx() as db:
        db.execute(
            "create table art_sources(pid text,asset text,source text,batch text)"
        )
        db.executemany(
            "insert into art_sources values(?,?,?,'test')",
            [(desk.pid, shot, a), (desk.pid, a, b), (desk.pid, b, a)],
        )
    deny(desk, b, "仅内部")
    reply = post(desk)
    assert reply.status_code == 422 and "过期" in reply.json()["detail"]


@pytest.mark.parametrize(
    "change,code,reason",
    [
        ("withdraw", 422, "撤回"),
        ("movie", 422, "成片发生变化"),
        ("revision", 409, "已更新"),
        ("report", 422, "回执发生变化"),
    ],
)
def test_change_during_scan_discards_result(desk, monkeypatch, change, code, reason):
    copies = []

    def scanned(copy, *args):
        copies.append(copy)
        assert copy.parent != desk.folder and local.sha(copy) == desk.report["sha256"]
        if change == "withdraw":
            deny(desk, desk.report["sha256"])
        elif change == "movie":
            (desk.folder / "movie.mp4").write_bytes(b"changed")
        elif change == "revision":
            p = desk.store.read(desk.pid)[1]
            p.title = "新版"
            desk.store.save(desk.pid, 1, p, "test")
        else:
            desk.report["warnings"] = ["changed"]
            with desk.store.tx() as db:
                db.execute(
                    "update build set report=? where pid=?",
                    (json.dumps(desk.report), desk.pid),
                )
        return {
            "coverage_complete": True,
            "decoded": desk.report["frames"],
            "issues": [],
            "flagged_frames": 0,
        }

    monkeypatch.setattr(local, "visual", scanned)
    reply = post(desk)
    assert reply.status_code == code and reason in reply.json()["detail"]
    assert not copies[0].parent.exists()


def test_movie_identity_file_type_and_budget(desk, monkeypatch):
    movie = desk.folder / "movie.mp4"
    saved = movie.rename(desk.folder / "original")
    movie.symlink_to(saved)
    assert post(desk).status_code == 422
    movie.unlink()
    movie.write_bytes(b"changed")
    assert "摘要" in post(desk).json()["detail"]
    monkeypatch.setattr("frametrace.media_next.workspace_review.MAX_BYTES", 1)
    assert "容量" in post(desk).json()["detail"]


def test_bad_receipt_and_scan_limits(desk, monkeypatch):
    monkeypatch.setattr(
        local, "streams", lambda *_: pytest.fail("receipt must be validated first")
    )
    r = desk.report
    second = r["shots"][1]
    second["start_frame"] += 1
    receipt(desk)
    assert "起点" in post(desk).json()["detail"]
    second["start_frame"] -= 1
    for frames, fps, w, h in [
        (4321, 30, 1280, 720),
        (4000, 20, 1280, 720),
        (1000, 24, 4096, 2160),
    ]:
        r.update(frames=frames, fps=fps, width=w, height=h)
        second.update(frames=frames - second["start_frame"], end_frame=frames)
        receipt(desk)
        assert "预算" in post(desk).json()["detail"]
    del second["sha256"]
    receipt(desk)
    assert post(desk).status_code == 422
    del r["shots"]
    receipt(desk)
    assert post(desk).status_code == 422


def test_unavailable_or_malformed_decoder(desk, monkeypatch):
    def fail(*args):
        raise subprocess.TimeoutExpired("private/path", 1)

    monkeypatch.setattr(local, "streams", fail)
    reply = post(desk)
    assert reply.status_code == 422 and "private/path" not in reply.text
    monkeypatch.setattr(local, "streams", lambda *_: ({}, []))
    assert post(desk).status_code == 422
    monkeypatch.setattr(
        local,
        "streams",
        lambda *_: (
            {**desk.report, "duration": 181, "nb_frames": desk.report["frames"]},
            [],
        ),
    )
    assert "预算" in post(desk).json()["detail"]


def test_incomplete_scan_cannot_report_clean(desk, monkeypatch):
    video = {
        "issues": [],
        "coverage_complete": False,
        "flagged_frames": 0,
        "decoded": 1,
    }
    monkeypatch.setattr(local, "visual", lambda *_: video)
    assert post(desk).status_code == 422
    video["coverage_complete"] = True
    assert post(desk).status_code == 422
    video.update(coverage_complete=False, issues=["frames"])
    reply = post(desk).raise_for_status().json()
    assert reply["state"] == "blocked" and not reply["pages"]


def test_changed_sidecars_rejected_before_decode(desk, monkeypatch):
    monkeypatch.setattr(
        local, "streams", lambda *_: pytest.fail("do not open a mismatched build")
    )
    for name, field in (("quality.json", "warnings"), ("project.json", "title")):
        path = desk.folder / name
        original = path.read_bytes()
        data = json.loads(original)
        data[field] = "已更换"
        path.write_text(json.dumps(data), encoding="utf-8")
        assert post(desk).status_code == 422
        path.write_bytes(original)
