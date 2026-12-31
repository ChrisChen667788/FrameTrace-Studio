import json
import shutil
import subprocess
import sys
import wave
from contextlib import closing
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest
from PIL import Image
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from frametrace.local_jobs import Queue, initialize, media, pages, transfer
from frametrace.local_jobs.queue import identity, slots


def pdf(path, count=1, blank=None):
    writer = PdfWriter()
    name = NameObject
    font = DictionaryObject(
        {
            name("/Type"): name("/Font"),
            name("/Subtype"): name("/Type1"),
            name("/BaseFont"): name("/Helvetica"),
        }
    )
    for i in range(1, count + 1):
        page = writer.add_blank_page(width=220, height=100)
        if i == blank:
            continue
        page[name("/Resources")] = DictionaryObject(
            {name("/Font"): DictionaryObject({name("/F1"): font})}
        )
        body = DecodedStreamObject()
        body.set_data(f"BT /F1 10 Tf 10 55 Td (sample page {i}) Tj ET".encode())
        page[name("/Contents")] = writer._add_object(body)
    writer.write(path)
    return path


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "project"
    initialize(root, objects=tmp_path)
    paper = pdf(tmp_path / "test.pdf")
    now = [2_000_000_000]
    with closing(Queue(root, lambda: now[0])) as q:
        yield q, root, paper, now


def submit(q, paper, series="test", **args):
    (batch,) = q.submit(paper, series=series, approved=True, **args)
    return batch


def cli(root):
    return [sys.executable, "-B", "-m", "frametrace.local_jobs", "--root", str(root)]


def run(root, *args):
    return json.loads(
        subprocess.check_output([*cli(root), *map(str, args)], text=True, timeout=30)
    )


def frame(path):
    Image.linear_gradient("L").convert("RGB").save(path)
    return path


requires_codec = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="requires local FFmpeg",
)


@requires_codec
def test_real_movie_in_parallel_processes(tmp_path):
    root = tmp_path / "movie"
    run(root, "init", "--cache", tmp_path, "--models", tmp_path, "--output", tmp_path)
    source = frame(tmp_path / "source.png")
    original = source.read_bytes()
    audio = tmp_path / "a.wav"
    with wave.open(str(audio), "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", "NONE"))
        f.writeframes(bytes(2 * 24000))
    (batch,) = run(
        root,
        "submit",
        source,
        "--series",
        "movie",
        "--approved",
        "--width",
        320,
        "--height",
        180,
        "--count",
        24,
        "--fps",
        24,
        "--audio",
        audio,
    )
    assert run(root, "estimate", batch)["serial_frame_seconds"] > 0
    assert run(root, "worker", "--limit", 2)["completed"] == 2
    workers = [
        subprocess.Popen(
            [*cli(root), "worker", "--node", node], stdout=subprocess.PIPE, text=True
        )
        for node in ("a", "b")
    ]
    stats = [json.loads(worker.communicate(timeout=30)[0]) for worker in workers]
    assert len({s["pid"] for s in stats}) == 2
    assert sum(s["completed"] for s in stats) == 23
    info = run(root, "status", batch, "--trace")
    assert info["state"] == "done" and not info["independent_acceptance"]
    assert "source.png" not in json.dumps(info)
    assert [p["idx"] for p in info["parts"][:-1]] == list(range(24))
    assert len({p["content"] for p in info["parts"]}) > 2
    with closing(Queue(root)) as q:
        movie = q.read("output", info["parts"][-1]["content"], ".mp4")
        assert movie.stat().st_size > 1000
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-xerror",
                "-i",
                str(movie),
                "-map",
                "0:a",
                "-map",
                "0:v",
                "-f",
                "null",
                "-",
            ],
            check=True,
            timeout=20,
        )
        assert source.read_bytes() == original
        assert transfer(q, batch, approved=True)["transferred"] == [0]
        movie.unlink()
        transfer(q, batch, approved=True, action="fetch")
        assert movie.is_file()


def test_page_index_and_resume_at_100(project):
    q, root, paper, now = project
    batch = submit(q, pdf(paper, 100), references=[2, 67])
    assert q.work("a", limit=30)["completed"] == 30
    assert pages(q, batch)["missing"] == list(range(31, 101))
    with closing(Queue(root, lambda: now[0])) as other:
        assert other.work("b")["completed"] == 70
        assert transfer(other, batch, approved=True, limit=49)["remaining"] == 51
    report = transfer(q, batch, approved=True)
    assert report["verified_existing"] == list(range(1, 50))
    assert report["transferred"] == list(range(50, 101))
    report = pages(q, batch)
    assert not report["missing"] and not report["pending"]
    assert [p["page"] for p in report["mapping"] if p["referenced"]] == [2, 67]
    for p in report["mapping"]:
        path = q.read("objects", p["hash"], ".pdf")
        assert (
            PdfReader(path).pages[0].extract_text().strip()
            == f"sample page {p['page']}"
        )


def test_failed_page_blocks_child_but_not_independent(project):
    q, root, paper, _now = project
    a = submit(q, pdf(root.parent / "missing.pdf", 3, 2))
    b = submit(q, paper, "child", after=[a])
    c = submit(q, paper, "separate")
    assert q.work("a")["failed"] == 1
    assert q.status(a)["state"] == "error"
    assert pages(q, a)["missing"] == [2, 3]
    assert q.status(b)["blocked_by"] == [a]
    assert q.status(c)["state"] == "done"


def test_daily_across_dst_and_repeated_resume(project):
    q, _root, paper, _now = project
    plan = {
        "approved": True,
        "series": "series",
        "zone": "America/New_York",
        "local": "2026-03-06 09:00",
        "days": 100,
    }
    batches = q.submit(paper, **plan)
    assert q.submit(paper, **plan) == batches
    assert q.status(batches[2])["due"] - q.status(batches[1])["due"] == 23 * 3600
    with pytest.raises(ValueError):
        q.submit(paper, **plan, prefs="changed")
    assert q.work("a", limit=20)["processed"] == 20
    assert q.work("b")["completed"] == 80
    assert all(q.status(i)["parts"][0]["tries"] == 1 for i in batches)
    assert not q.claim("c")
    with pytest.raises(ValueError):
        slots("2026-03-08 02:30", "America/New_York", 0, 1)
    assert (
        slots("2026-11-01 01:30", "America/New_York", 1, 1)[0]
        - slots("2026-11-01 01:30", "America/New_York", 0, 1)[0]
        == 3600
    )


def test_scope_suspend_and_fences(project):
    q, _root, paper, _now = project
    diag = submit(q, paper, "inspect", lane="diagnostic")
    prod = submit(q, paper, "produce")
    first = q.claim("a")
    assert first["batch"] == diag
    q.diagnostics(False)
    assert not q.finish(first, b"stale", 0, {})
    assert q.work("b")["processed"] == 1
    assert q.status(prod)["state"] == "done"
    q.diagnostics(True)
    lease = q.claim("b")
    q.control(diag, "pause")
    assert not q.finish(lease, b"late", 0, {})
    q.control(diag, "resume")
    q.control(diag, "cancel")
    assert not q.claim("c")
    with pytest.raises(ValueError):
        q.control(diag, "resume")
    assert q.status(diag)["state"] == "cancelled"


def test_killed_lease_reassigned(project):
    q, root, paper, now = project
    batch = submit(q, paper)
    code = """from frametrace.local_jobs import Queue
import os,sys
q=Queue(sys.argv[1],lambda:2000000000)
assert q.claim('gone',ttl=3)
os._exit(41)"""
    assert (
        subprocess.run(
            [sys.executable, "-B", "-c", code, str(root)], timeout=20, check=False
        ).returncode
        == 41
    )
    assert q.claim("next") is None
    now[0] += 3
    assert q.work("next")["completed"] == 1
    report = q.status(batch, True)
    assert report["retries"] == 1
    assert "interrupted" in {e["fault"] for e in report["events"]}


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (TimeoutError(), "timeout"),
        (PermissionError(), "denied"),
        (OSError(28, "space"), "quota"),
        (ValueError(), "decode"),
    ],
)
def test_failed_worker_resumable(project, error, reason, monkeypatch):
    q, _, paper, _ = project
    batch = submit(q, paper)

    def fail(*args):
        raise error

    with monkeypatch.context() as mp:
        mp.setattr(media, "execute", fail)
        assert q.work("a")["failed"] == 1
    assert reason in {e["fault"] for e in q.status(batch, True)["events"]}
    q.control(batch, "resume")
    assert q.work("b")["completed"] == 1


def test_hold_on_mount_replacement(project):
    q, root, paper, _ = project
    batch = submit(q, paper)
    cache = root / "cache"
    cache.rename(root / "away")
    cache.mkdir()
    (cache / ".project").write_text(q.uid)
    assert q.work("a")["held"] == 1
    assert q.status(batch, True)["events"][-1]["fault"] == "offline"
    cache.rename(root / "substitute")
    (root / "away").rename(cache)
    q.control(batch, "resume")
    assert q.work("a")["completed"] == 1


@requires_codec
@pytest.mark.parametrize("reason", ["quota", "denied", "offline"])
def test_readonly_space_and_missing_codec(project, monkeypatch, reason):
    q, root, _, _ = project
    batch = submit(q, frame(root.parent / "img.png"))
    with monkeypatch.context() as mp:
        if reason == "quota":
            disk = shutil.disk_usage(root)._replace(free=0)
            mp.setattr(shutil, "disk_usage", lambda p: disk)
        elif reason == "offline":
            mp.setenv("PATH", "")
        else:
            (root / "output").chmod(0o500)
        try:
            assert q.work("a")["held"] == 1
        finally:
            (root / "output").chmod(0o700)
        assert q.status(batch, True)["events"][-1]["fault"] == reason
    assert not list((root / "output").glob("*.mp4"))


def test_clock_revoke_and_binding(project):
    q, _root, paper, now = project
    batch = submit(q, paper, ttl=80)
    assert q.work("a")["completed"] == 1
    snapshot = identity(q._job(batch))
    q.renew(batch, "input_url", 1, **snapshot)
    assert transfer(q, batch, approved=True)["transferred"] == [1]
    now[0] += 1
    with pytest.raises(PermissionError):
        transfer(q, batch, approved=True)
    assert transfer(q, batch, action="fetch", approved=True)["transferred"] == [1]
    with pytest.raises(ValueError):
        q.renew(batch, "input_url", 60, **(snapshot | {"revision": 2}))
    q.renew(batch, "input_url", 60, **snapshot)
    q.renew(batch, "output_url", 1, **snapshot)
    now[0] += 1
    with pytest.raises(PermissionError):
        transfer(q, batch, action="fetch", approved=True)
    assert transfer(q, batch, approved=True)["verified_existing"] == [1]
    q.control(batch, "revoke")
    with pytest.raises(PermissionError):
        q.renew(batch, "input_url", 60, **snapshot)
    with pytest.raises(PermissionError):
        pages(q, batch)


def test_expire_during_commit(project, monkeypatch):
    q, _root, paper, now = project
    batch = submit(q, paper, ttl=10)
    original = q.write

    def slow(*args):
        result = original(*args)
        now[0] += 10
        return result

    monkeypatch.setattr(q, "write", slow)
    assert q.work("a")["held"] == 1
    assert not q.status(batch)["parts"][0]["content"]
    with pytest.raises(PermissionError):
        q.control(batch, "resume")


def test_http_store_verified_resume(project):
    q, root, paper, _ = project
    batch = submit(q, pdf(paper, 3))
    assert q.work("a")["completed"] == 3
    saved = {}
    puts = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            data = saved.get(self.path)
            self.send_response(404 if data is None else 200)
            self.end_headers()
            if data:
                self.wfile.write(data)

        def do_PUT(self):
            assert self.headers.get("If-None-Match") == "*"
            puts.append(self.path)
            saved[self.path] = self.rfile.read(int(self.headers.get("Content-Length")))
            self.send_response(201)
            self.end_headers()

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        mapping = dict(batch=batch, objects={}, **identity(q._job(batch)))
        for p in q.status(batch)["parts"]:
            url = f"http://127.0.0.1:{server.server_port}/{p['idx']}?private-key"
            mapping["objects"][str(p["idx"])] = {
                "get": url,
                "put": url,
                "content": p["content"],
            }
        try:
            with pytest.raises(ValueError):
                transfer(q, batch, approved=True, mapping=mapping)
            transfer(q, batch, approved=True, mapping=mapping, network=True, limit=2)
            report = transfer(q, batch, approved=True, mapping=mapping, network=True)
            assert report["verified_existing"] == [1, 2]
            assert len(puts) == 3
            assert b"private-key" not in (root / "tasks.db").read_bytes()
            saved[puts[0]] = b"changed"
            with pytest.raises(ValueError):
                transfer(q, batch, approved=True, mapping=mapping, network=True)
            assert len(puts) == 3
        finally:
            server.shutdown()
            thread.join()


@requires_codec
def test_offline_frame_relay_and_stale_return(tmp_path):
    root = tmp_path / "coordinator"
    run(root, "init")
    (batch,) = run(
        root,
        "submit",
        frame(tmp_path / "original.png"),
        "--series",
        "offline",
        "--count",
        3,
        "--approved",
        "--width",
        80,
        "--height",
        40,
        "--input-url-ttl",
        600,
    )
    ticket = tmp_path / "ticket"
    receipt = tmp_path / "receipt"
    run(root, "dispatch", batch, ticket, "--approved", "--node", "mobile")
    assert "original.png" not in ticket.read_text()
    subprocess.run(
        [sys.executable, "-B", "-m", "frametrace.local_jobs.relay", ticket, receipt],
        check=True,
        timeout=15,
    )
    packet = json.loads(receipt.read_text())
    packet["index"] = 2
    wrong = tmp_path / "wrong"
    wrong.write_text(json.dumps(packet))
    from frametrace.local_jobs.relay import collect

    with closing(Queue(root)) as q, pytest.raises(ValueError):
        collect(q, wrong)
    assert run(root, "collect", receipt)["verified"]
    with closing(Queue(root)) as q, pytest.raises(ValueError):
        collect(q, receipt)
    assert run(root, "worker")["completed"] == 3


def test_revise_missing_page_revokes_descendants(project):
    q, root, paper, _now = project
    old = submit(q, pdf(root.parent / "old.pdf", 5, 3), "old")
    child = submit(q, paper, "child", after=[old])
    leaf = submit(q, paper, "leaf", after=[child])
    q.work("a")
    assert pages(q, old)["missing"] == [3, 4, 5]
    with pytest.raises(ValueError):
        submit(q, paper, "new", supersedes=old)
    assert q.status(old)["state"] == "error"
    fixed = submit(
        q, pdf(root.parent / "fixed.pdf", 5), "new", supersedes=old, revision=2
    )
    assert all(q.status(key)["state"] == "revoked" for key in (old, child, leaf))
    assert q.work("b")["completed"] == 5
    assert not pages(q, fixed)["missing"]
    with pytest.raises(ValueError):
        q.control(old, "resume")


@pytest.mark.parametrize("clock", ["object", "retention", "input_url", "output_url"])
def test_one_expired_clock_per_run(project, clock):
    q, _root, paper, now = project
    batch = submit(q, paper, expires={clock: 5})
    q.work("a")
    transfer(q, batch, approved=True)
    now[0] += 5
    assert q.status(batch)["expired"] == [clock]
    for action in ("send", "fetch"):
        if (clock in ("object", "input_url") and action == "fetch") or (
            clock == "output_url" and action == "send"
        ):
            assert transfer(q, batch, approved=True, action=action)
        else:
            with pytest.raises(PermissionError):
                transfer(q, batch, approved=True, action=action)


def test_unapproved_future_and_active_revoke(project):
    q, _root, paper, now = project
    with pytest.raises(ValueError):
        q.submit(paper, series="test")
    batch = submit(
        q, paper, "later", zone="Asia/Shanghai", local="2035-02-01 10:30", ttl=3600
    )
    assert q.claim("early") is None
    now[0] = q.status(batch)["due"]
    assert q.work("later")["held"] == 1
    batch = submit(q, paper, "active")
    lease = q.claim("a")
    q.control(batch, "revoke")
    assert not q.finish(lease, b"late", 0, {})
    assert not q.status(batch)["parts"][0]["content"]
