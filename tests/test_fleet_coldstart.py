"""Deterministic diagnostic checks; the real, single local service is run separately."""

import ast
import json
import subprocess
from contextlib import contextmanager, nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from tools import fleet_coldstart as cold


def test_original_gate_matches_coordinator():
    # Detect threshold drift without importing a real service into the fast suite.
    tree = ast.parse((cold.ROOT / "tests/test_fleet.py").read_text())
    fn = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "coordinator"
    )
    calls = {
        ast.unparse(node.func): node
        for node in ast.walk(fn)
        if isinstance(node, ast.Call)
    }
    assert ast.literal_eval(calls["range"].args[0]) == cold.ATTEMPTS == 120
    assert ast.literal_eval(calls["time.sleep"].args[0]) == cold.INTERVAL == 0.05
    timeout = next(
        k.value
        for k in calls["socket.create_connection"].keywords
        if k.arg == "timeout"
    )
    assert ast.literal_eval(timeout) == cold.CONNECT == 0.1


def test_child_has_only_private_workspace_and_loopback(monkeypatch, tmp_path):
    for key in ("SSLKEYLOGFILE", "HTTPS_PROXY", "CLOUD_SECRET", "PYTHONPATH"):
        monkeypatch.setenv(key, "inherited-marker")
    spawn = Mock()
    monkeypatch.setattr(cold.subprocess, "Popen", spawn)
    cold.launch(tmp_path, 1234)
    args = spawn.call_args.args[0]
    opts = spawn.call_args.kwargs
    assert args[1:4] == ["-m", "frametrace.enterprise8.fleet", "serve"]
    assert args[args.index("--bind") + 1] == "127.0.0.1"
    assert "--allow-lan" not in args and "--token" not in args
    assert opts["env"]["HOME"] == opts["env"]["TMPDIR"] == str(tmp_path)
    assert "inherited-marker" not in repr(opts["env"])
    assert opts["stderr"] == opts["stdout"] == opts["stdin"] == subprocess.DEVNULL
    assert opts["close_fds"]


@pytest.mark.parametrize(
    "opens,result,passed", [(120, True, True), (121, True, False), (None, False, False)]
)
def test_late_observation_never_repairs_a_timeout(monkeypatch, opens, result, passed):
    attempts = []
    sleeps = []

    def connect(address, timeout):
        assert address == ("127.0.0.1", 4321) and timeout == 0.1
        attempts.append(address)
        if len(attempts) != opens:
            raise ConnectionRefusedError
        return nullcontext()

    monkeypatch.setattr(
        cold,
        "time",
        SimpleNamespace(monotonic=lambda: sum(sleeps), sleep=sleeps.append),
    )
    monkeypatch.setattr(cold.socket, "create_connection", connect)
    data = {"stages_ms": {}}
    assert cold.wait_tcp(SimpleNamespace(poll=lambda: None), 4321, 0, data) is result
    assert data["original_gate_passed"] is passed
    assert len(attempts) == data["tcp_attempts"] == (opens or 180)
    assert sleeps == [0.05] * (len(attempts) - int(result))
    if not passed:
        assert data["stages_ms"]["original_timeout"] == 6000.0
    if not result:
        assert data["status"] == "startup_timeout"


@pytest.mark.parametrize(
    "passed,issuer_seen,member,status",
    [
        (True, True, "maker", "ready"),
        (False, True, "maker", "late_ready"),
        (True, False, "maker", "state_rejected"),
        (True, True, "other", "state_rejected"),
    ],
)
def test_tls_alone_does_not_prove_readiness(
    monkeypatch, passed, issuer_seen, member, status
):
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps({"member": member}).encode()
    transport = Mock(return_value=connection)
    monkeypatch.setattr(cold.http.client, "HTTPSConnection", transport)
    data = {"original_gate_passed": passed, "stages_ms": {}}
    cold.check_state(
        4321, object(), "sensitive-marker", [1] if issuer_seen else [], 0, data
    )
    assert transport.call_args.args == ("127.0.0.1", 4321)
    assert connection.request.call_args.args == ("GET", "/api/team/Studio/cad/1/state")
    assert data["status"] == status
    assert "sensitive-marker" not in json.dumps(data)
    connection.close.assert_called_once_with()


def test_early_process_exit_stops_polling(monkeypatch):
    connect = Mock()
    monkeypatch.setattr(cold.socket, "create_connection", connect)
    data = {}
    process = SimpleNamespace(poll=lambda: 1)
    assert not cold.wait_tcp(process, 4321, 0, data)
    assert data == {"status": "coordinator_exited", "original_gate_passed": False}
    assert cold.reap(process) == "already_exited"
    connect.assert_not_called()


@pytest.mark.parametrize("stuck", [True, False])
def test_auth_error_redacts_error_and_reaps_process(monkeypatch, stuck, capsys):
    paths = []
    secret = "sensitive-marker"

    @contextmanager
    def fixture(root):
        paths.append(root)
        yield object(), secret, []

    process = Mock()
    process.poll.return_value = None
    process.returncode = -9 if stuck else -15
    process.wait.side_effect = (
        [subprocess.TimeoutExpired("serve", 15), -9] if stuck else [-15]
    )
    monkeypatch.setattr(cold, "fixture", fixture)
    monkeypatch.setattr(cold, "launch", Mock(return_value=process))
    monkeypatch.setattr(cold, "wait_tcp", Mock(return_value=True))
    monkeypatch.setattr(
        cold.http.client, "HTTPSConnection", Mock(side_effect=OSError(secret))
    )
    report = cold.diagnose()
    assert report["status"] == "failed" and report["stage"] == "mtls"
    assert report["shutdown"] == ("killed" if stuck else "terminated")
    assert (
        not report["physical_machines_verified"]
        and not report["enterprise_login_verified"]
    )
    assert not paths[0].exists()
    assert secret not in json.dumps(report) + str(capsys.readouterr())
    process.terminate.assert_called_once_with()
    assert process.kill.call_count == int(stuck)
    assert process.wait.call_count == 1 + int(stuck)
