"""One fresh local fleet process, not a render/load test.

Run from a development checkout: python -B -m tools.fleet_coldstart
Outputs one JSON report. A late listen, failed authentication or forced kill
returns nonzero even if the diagnostic observation eventually succeeds.
"""

import http.client
import json
import os
import runpy
import secrets
import signal
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
from contextlib import closing, contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOOPBACK = "127.0.0.1"
# Mirror tests/test_fleet.py::coordinator. 120 attempts, NOT a fixed 6 s cutoff.
ATTEMPTS = 120
CONNECT = 0.1
INTERVAL = 0.05
EXTRA_OBSERVATIONS = 60


def elapsed(start):
    return round((time.monotonic() - start) * 1000, 3)


def child_env(root):
    # Explicit allowlist. Do not forward proxy, SSLKEYLOGFILE or cloud credentials.
    return {
        "PATH": os.defpath,
        "HOME": str(root),
        "TMPDIR": str(root),
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
    }


@contextmanager
def fixture(root):
    # Only reuse fixture helpers. Do not invoke drill(), a worker or a renderer.
    helpers = runpy.run_path(str(ROOT / "tests" / "test_fleet.py"))
    write = helpers["write"]
    generate = helpers["pki"](root)
    cert = generate("maker")
    workspace = root / "workspace"
    workspace.mkdir()
    with closing(sqlite3.connect(workspace / "workspace.sqlite")) as db, db:
        db.execute(
            "create table revision(pid text,v int,body text,reason text,primary key(pid,v))"
        )
        db.execute(
            "insert into revision values('cad',1,?,'seed')",
            (helpers["sample"]("flange").model_dump_json(),),
        )
    secret = secrets.token_hex(16)
    write(root / "gateway.secret", secret)
    with helpers["issuer"](root, secret) as (origin, tokens, queries):
        now = int(time.time())
        access = secrets.token_urlsafe(24)
        tokens[access] = {
            "active": True,
            "iss": origin,
            "sub": "id-maker",
            "client_id": "app",
            "scope": "ft:maker",
            "exp": now + 900,
            "aud": ["studio"],
            "cnf": {"x5t#S256": cert},
        }
        rule = {
            "tenant": "Studio",
            "pid": "cad",
            "name": "maker",
            "role": "maker",
            "cert": cert,
            "client_id": "app",
            "sub": "id-maker",
            "until": now + 3600,
        }
        write(root / "policy.json", json.dumps({"bindings": [rule]}))
        write(
            root / "provider.json",
            json.dumps(
                {
                    "issuer": origin,
                    "introspection": origin + "/inspect",
                    "audience": "studio",
                    "client_id": "gateway",
                    "secret_file": str(root / "gateway.secret"),
                    "ca": str(root / "ca.crt"),
                    "policy": str(root / "policy.json"),
                }
            ),
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=root / "ca.crt")
        context.load_cert_chain(root / "maker.crt", root / "maker.key")
        yield context, access, queries


def launch(root, port):
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "frametrace.enterprise8.fleet",
            "serve",
            root / "workspace",
            "--provider",
            root / "provider.json",
            "--bind",
            LOOPBACK,
            "--port",
            str(port),
            "--cert",
            root / "server.crt",
            "--key",
            root / "server.key",
            "--ca",
            root / "ca.crt",
        ],
        cwd=ROOT,
        env=child_env(root),
        close_fds=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def wait_tcp(process, port, start, report):
    for index in range(1, ATTEMPTS + EXTRA_OBSERVATIONS + 1):
        if process.poll() is not None:
            report["original_gate_passed"] = False
            report["status"] = "coordinator_exited"
            return False
        report["tcp_attempts"] = index
        try:
            with socket.create_connection((LOOPBACK, port), timeout=CONNECT):
                report["stages_ms"]["tcp"] = elapsed(start)
                report["original_gate_passed"] = index <= ATTEMPTS
                return True
        except OSError:
            time.sleep(INTERVAL)
        if index == ATTEMPTS:
            # Keep the original failure, then collect bounded, diagnostic-only evidence.
            report["original_gate_passed"] = False
            report["stages_ms"]["original_timeout"] = elapsed(start)
            report["loadavg_at_timeout"] = os.getloadavg()
            report["stage"] = "observe_late_listen"
    report["status"] = "startup_timeout"
    return False


def check_state(port, context, access, queries, start, report):
    report["stage"] = "mtls"
    with closing(
        http.client.HTTPSConnection(LOOPBACK, port, context=context, timeout=8)
    ) as conn:
        conn.connect()
        report["stages_ms"]["mtls"] = elapsed(start)
        report["stage"] = "authenticated_state"
        conn.request(
            "GET",
            "/api/team/Studio/cad/1/state",
            headers={"Authorization": "Bearer " + access, "X-FrameTrace": "fleet"},
        )
        response = conn.getresponse()
        report["http_status"] = response.status
        if (
            response.status != 200
            or json.loads(response.read(1024 * 1024)).get("member") != "maker"
            or not queries
        ):
            report["status"] = "state_rejected"
            return
        report["stages_ms"]["ready"] = elapsed(start)
        report["stage"] = "ready"
        report["status"] = "ready" if report["original_gate_passed"] else "late_ready"


def reap(process):
    if process.poll() is not None:
        return "already_exited"
    process.terminate()
    try:
        process.wait(timeout=15)
        return "terminated"
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)
        return "killed"


def diagnose():
    report = {
        "schema": "fleet-coldstart/1",
        "scope": "one process, one loopback host, fresh workspace; OS caches not flushed",
        "physical_machines_verified": False,
        "enterprise_login_verified": False,
        "original_gate": {
            "attempts": ATTEMPTS,
            "connect_timeout_s": CONNECT,
            "sleep_s": INTERVAL,
        },
        "extra_observation_limit": EXTRA_OBSERVATIONS,
        "original_gate_passed": None,
        "stages_ms": {},
        "stage": "fixture",
        "status": "failed",
        "cpu_count": os.cpu_count(),
        "loadavg_start": os.getloadavg(),
    }
    before = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="ft-cold-") as temp:
            root = Path(temp).resolve()
            with fixture(root) as (context, access, queries):
                with socket.socket() as sock:
                    sock.bind((LOOPBACK, 0))
                    port = sock.getsockname()[1]
                report["fixture_ms"] = elapsed(before)
                report["stage"] = "spawn"
                start = time.monotonic()
                process = launch(root, port)
                try:
                    report["stages_ms"]["spawn"] = elapsed(start)
                    report["stage"] = "tcp"
                    if wait_tcp(process, port, start, report):
                        check_state(port, context, access, queries, start, report)
                finally:
                    stopped = time.monotonic()
                    report["probe_ms"] = elapsed(start)
                    report["shutdown"] = reap(process)
                    report["returncode"] = process.returncode
                    report["shutdown_ms"] = elapsed(stopped)
                    if queries:
                        report["stages_ms"]["issuer_request"] = round(
                            (queries[0] - start) * 1000, 3
                        )
                    if (
                        report["shutdown"] != "terminated"
                        and report["stage"] == "ready"
                    ):
                        report["status"] = "unexpected_shutdown"
    except Exception:  # noqa: BLE001 - do not log raw credentials or setup paths
        # Arbitrary OS, TLS and provider errors can contain sensitive material.
        # Only export a controlled stage and timings, never stderr or exception text.
        report["status"] = "failed"
    report["loadavg_end"] = os.getloadavg()
    report["total_ms"] = elapsed(before)
    return report


def _stop(signum, frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    # CLI only. A stop request should unwind the server and temporary credentials.
    signal.signal(signal.SIGTERM, _stop)
    if __package__ is None:
        sys.path.insert(0, str(ROOT))
    try:
        result = diagnose()
    except KeyboardInterrupt:
        raise SystemExit(130) from None
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result["status"] == "ready" else 1)
