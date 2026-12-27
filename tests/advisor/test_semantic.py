"""Offline worker contract. These tests never require an embedding installation."""

import io
import json
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from frametrace.advisor import semantic as s
from frametrace.advisor import semantic_worker as worker


@pytest.fixture
def local(monkeypatch, tmp_path):
    s._stop()
    monkeypatch.setattr(s, "_failed", None)
    monkeypatch.setattr(s, "_retry_at", 0.0)
    monkeypatch.setenv("FT_ADVISOR_EMBED", "1")
    monkeypatch.setenv("FT_ADVISOR_EMBED_DIR", str(tmp_path))
    for name in worker.FILES:
        (tmp_path / name).write_bytes(b"fixture")
    yield tmp_path
    s._stop()


def test_off_by_default(local, monkeypatch):
    def forbidden(*_):
        pytest.fail("unexpected model process")

    monkeypatch.setattr(s, "_start", forbidden)
    monkeypatch.delenv("FT_ADVISOR_EMBED")
    assert s.suggest("检查不明确的台账") == []
    for value in ("0", "true", "on", "2"):
        monkeypatch.setenv("FT_ADVISOR_EMBED", value)
        assert s.suggest("检查不明确的台账") == []
    monkeypatch.setenv("FT_ADVISOR_EMBED", "1")
    for task in ("", "   ", "a" * 701, "\0", None):
        assert s.suggest(task) == []
    (local / "model.safetensors").unlink()
    (local / "pytorch_model.bin").write_bytes(b"refuse")
    assert s.suggest("检查不明确的台账") == []


def test_fixed_snapshot_and_no_network(local):
    with pytest.raises(ValueError, match="snapshot mismatch"):
        worker._check_model(local)
    for name in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        with pytest.raises(PermissionError):
            worker._no_network(name, ())
    worker._no_network("open", ())


def test_subprocess_isolation(local, monkeypatch):
    monkeypatch.setenv("HF_HUB_OFFLINE", "0")
    monkeypatch.setenv("PYTHONPATH", "ignored")
    monkeypatch.setenv("NOT_FOR_WORKER", "unrelated")

    def observe(argv, **kwargs):
        assert argv[:4] == ["selected-python", "-I", "-B", "-u"]
        assert argv[-1] == str(local) and argv[-2].endswith("semantic_worker.py")
        assert kwargs["close_fds"] and not kwargs.get("shell")
        env = kwargs["env"]
        assert (
            env["HF_HUB_OFFLINE"]
            == env["TRANSFORMERS_OFFLINE"]
            == env["HF_HUB_DISABLE_TELEMETRY"]
            == "1"
        )
        assert "NOT_FOR_WORKER" not in env and "PYTHONPATH" not in env
        return True

    monkeypatch.setattr(s.subprocess, "Popen", observe)
    assert s._start("selected-python", local)


def test_concurrent_serial_cold_start(local, monkeypatch):
    processes = []
    code = """
import json,sys
first=True
for line in sys.stdin.buffer:
    q=json.loads(line)
    assert ("documents" in q)==first
    if first:assert len(q["documents"])>=4
    first=False
    n=int(q["task"])
    print(json.dumps([[n,.8],[5,.7],[6,.6],[7,.5]]),flush=True)
"""

    def spawn(*_):
        process = subprocess.Popen(
            [sys.executable, "-I", "-u", "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        processes.append(process)
        return process

    monkeypatch.setattr(s, "_start", spawn)
    ids = sorted(s.registry())
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(s.suggest, ["0", "1", "2", "3"] * 3))
    assert len(processes) == 1
    for i, rows in enumerate(results):
        assert rows[0] == {"id": ids[i % 4], "similarity": 0.8} and len(rows) == 4
    processes[0].kill()
    processes[0].wait(timeout=2)
    assert s.suggest("0") == results[0] and len(processes) == 2


def test_offline_start_failure(local, monkeypatch):
    monkeypatch.setenv("FT_ADVISOR_EMBED_PYTHON", str(local / "missing-python"))
    assert s.suggest("故障时返回空列表") == [] and s._process is None


def test_timeout_reaps_worker_and_cools_down(local, monkeypatch):
    processes = []

    def hang(*_):
        process = subprocess.Popen(
            [sys.executable, "-I", "-c", "import time;time.sleep(20)"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        processes.append(process)
        return process

    monkeypatch.setattr(s, "_start", hang)
    monkeypatch.setattr(s, "_COLD_TIMEOUT", 0.12)
    start = time.monotonic()
    assert s.suggest("超时测试") == []
    assert time.monotonic() - start < 3
    assert processes[0].poll() is not None and s._process is None
    assert s.suggest("下一次不应反复冷启动") == [] and len(processes) == 1


@pytest.mark.parametrize(
    "bad",
    [
        [0, 9],
        [1, 0.9],
        [700, 0.7],
        [-1, 0.7],
        [True, 0.6],
        [0, float("nan")],
        [0, "0.7"],
        [0, 0.7, "unexpected"],
    ],
)
def test_invalid_worker_result(local, monkeypatch, bad):
    class Broken:
        stdin = io.BytesIO()
        stdout = io.BytesIO(
            json.dumps([bad, [1, 0.7], [2, 0.6], [3, 0.4]]).encode() + b"\n"
        )

        def kill(self):
            pass

        def wait(self, timeout):
            pass

    monkeypatch.setattr(s, "_start", lambda *_: Broken())
    assert s.suggest("答复契约") == [] and s._process is None
