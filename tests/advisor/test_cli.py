"""CLI boundary tests. Transport is substituted, all app data stays in tmp_path."""

import io
import json
import stat

import pytest
from fastapi.testclient import TestClient

from frametrace.advisor import cli
from frametrace.app import create_app
from frametrace.store import Store

PID = "a" * 32
ARGS = ["--project", PID, "--revision", "1"]
TASK = "净用电与锁定量复算"
ORDER = {
    "task": TASK,
    "inputs": {
        "power_balance": {"unit": "MWh", "basis": "net", "load": 80, "locked": 63}
    },
}


@pytest.fixture
def desk(tmp_path, monkeypatch):
    # Only the optional first-start renderer is disabled.
    monkeypatch.setattr(Store, "submit", lambda *_: None)
    with TestClient(
        create_app(tmp_path / "desk"), headers={"X-FrameTrace": "local"}
    ) as client:
        pid = client.get("/api/projects").json()[1]["pid"]
        calls = []

        def post(endpoint, payload):
            calls.append(endpoint)
            response = client.post(endpoint, json=payload)
            if response.status_code != 200:
                raise cli.OrderError("本机服务拒绝")
            return response.json()

        monkeypatch.setattr(cli, "_post", post)
        yield pid, calls


def test_cli_stdin_plan_file_run(desk, tmp_path, monkeypatch, capsys):
    pid, calls = desk
    args = ["--project", pid, "--revision", "1"]
    raw = json.dumps(ORDER)
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(raw))
    assert cli.main(args) == 0
    summary = capsys.readouterr()
    assert json.loads(summary.out)["phase"] == "plan" and TASK not in summary.out
    assert len(calls) == 1 and calls[-1].endswith("/plan")
    source = tmp_path / "order.json"
    source.write_text(raw)
    out = tmp_path / "receipt.json"
    run = args + [str(source), "--run", "--export", str(out)]
    assert cli.main(run) == 0
    summary = json.loads(capsys.readouterr().out)
    receipt = json.loads(out.read_text())
    assert summary["status"] == "ok" and receipt["rid"] == summary["rid"]
    assert receipt["result"]["steps"][0]["output"]["exposure"] == "17"
    assert len(calls) == 3 and calls[-1].endswith("/execute")
    assert stat.S_IMODE(out.stat().st_mode) & 0o077 == 0
    assert cli.main(run) == 2 and len(calls) == 3
    assert json.loads(out.read_text()) == receipt and source.read_text() == raw
    assert cli.submit(pid, 1, ORDER, run=True)["rid"] == summary["rid"]


def test_browser_auto_order_with_empty_selection(desk):
    pid, calls = desk
    result = cli.submit(pid, 1, {**ORDER, "manual": []}, run=True)
    assert result["status"] == "ok" and len(calls) == 2


def test_cli_demo_and_incomplete(desk):
    pid, calls = desk
    order = {"task": TASK}
    plan = cli.submit(pid, 1, order, run=True)
    assert plan["status"] == "needs_input" and len(calls) == 1
    result = cli.submit(pid, 1, order, run=True, demo=True)
    assert result["status"] == "ok" and result["result"]["demo"] is True
    assert not result["result"]["approved"] and len(calls) == 3
    with pytest.raises(cli.OrderError):
        cli.submit(pid, 1, ORDER, run=True, demo=True)
    assert len(calls) == 3


def test_cli_manual_and_review(desk, monkeypatch, capsys):
    pid, calls = desk
    order = {
        "task": "双引擎页行定位",
        "manual": ["bank_anchor"],
        "inputs": {
            "bank_anchor": {
                "locations": [
                    {"id": "ROW1", "page": 1, "first": "标识A", "second": "标识B"}
                ],
                "quotes": [{"id": "K1", "page": 1, "line": "标识A"}],
            }
        },
    }
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps(order)))
    assert cli.main(["--project", pid, "--revision", "1", "--run"]) == 4
    data = capsys.readouterr()
    assert json.loads(data.out)["status"] == "review" and len(calls) == 2
    assert "标识" not in data.out + data.err


@pytest.mark.parametrize(
    "kind",
    [
        "restricted",
        "restricted_step",
        "missing",
        "stale",
        "wrong_demo",
        "blocked",
        "ask",
    ],
)
def test_cli_refuses_to_execute(monkeypatch, kind):
    calls = []

    def fake(endpoint, payload):
        calls.append(endpoint)
        step = {"id": "power_balance", "missing": []}
        result = {
            "status": "matched",
            "steps": [step],
            "demo": False,
            "token": "f" * 64,
            "context": {"pid": PID, "v": 1},
        }
        if kind == "restricted":
            result["restricted"] = True
        elif kind == "restricted_step":
            step["restricted"] = True
        elif kind == "missing":
            step["missing"] = ["load"]
        elif kind == "stale":
            result["context"]["v"] = 2
        elif kind == "wrong_demo":
            result["demo"] = True
        else:
            result["status"] = kind
        return result

    monkeypatch.setattr(cli, "_post", fake)
    if kind in ("ask", "blocked"):
        report = cli.submit(PID, 1, ORDER, run=True)
        assert report["phase"] == "plan" and report["status"] == kind
    else:
        with pytest.raises(cli.OrderError):
            cli.submit(PID, 1, ORDER, run=True)
    assert len(calls) == 1


@pytest.mark.parametrize("status", [307, 403, 409, 500, 200, None])
def test_cli_transport_no_retry_or_echo(monkeypatch, capsys, status):
    calls = []
    marker = "private-example"

    class FakeConnection:
        closed = False

        def __init__(self, host, port, timeout):
            assert (host, port) == ("127.0.0.1", 8826) and timeout > 0
            calls.append(self)

        def request(self, method, endpoint, body, headers):
            assert method == "POST" and endpoint == f"/api/advisor/{PID}/1/plan"
            assert (
                headers["X-FrameTrace"] == "local"
                and json.loads(body)["task"] == marker
            )

        def getresponse(self):
            if status is None:
                raise TimeoutError(marker)
            self.status = status
            return self

        def getheader(self, *args):
            return "application/json"

        def read(self, n):
            assert status == 200  # body for an error or redirect is never read
            return marker.encode()

        def close(self):
            self.closed = True

    monkeypatch.setattr(cli.http.client, "HTTPConnection", FakeConnection)
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(json.dumps({"task": marker})))
    assert cli.main(ARGS + ["--run"]) == 2
    output = capsys.readouterr()
    assert output.err and marker not in output.err and not output.out
    assert len(calls) == 1 and calls[0].closed


@pytest.mark.parametrize(
    "raw",
    [
        '{"task":"name","task":"private-example"}',
        '["private-example"]',
        '{"task":"private-example","demo":true,"inputs":{"a":{}}}',
        '{"task":"private-example","inputs":{"n":NaN}}',
        '{"task":"private-example","url":"http://host/"}',
    ],
)
def test_cli_invalid_input_stays_local(raw, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_post", lambda *_: pytest.fail("invalid work order sent"))
    monkeypatch.setattr(cli.sys, "stdin", io.StringIO(raw))
    assert cli.main(ARGS) == 2
    output = capsys.readouterr()
    assert output.err and "private-example" not in output.err and not output.out


def test_cli_no_overwrite_race(tmp_path, monkeypatch):
    dest = tmp_path / "shared.json"

    def fake(endpoint, payload):
        dest.write_text("prior")
        return {
            "status": "ask",
            "steps": [],
            "demo": False,
            "context": {"pid": PID, "v": 1},
        }

    monkeypatch.setattr(cli, "_post", fake)
    with pytest.raises(cli.OrderError):
        cli.submit(PID, 1, ORDER, export=dest)
    assert dest.read_text() == "prior"
