"""Exercise the actual GUI, HTTP planner and advisor.cli on a disposable sample."""

import argparse
import http.client
import json
import os
import secrets
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOST = "127.0.0.1"
PORT = 8826  # advisor.cli supports only this loopback port.


def require(ok, error):
    if not ok:
        raise ValueError(error)


def digest(data):
    return sha256(data).hexdigest()


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def write(path, data):
    with path.open("xb") as stream:
        stream.write(encode(data) + b"\n")


def get_json(path):
    return json.loads(path.read_bytes())


@contextmanager
def sandbox(out, ui):
    # Claim the actual CLI endpoint before making any request. Never reuse a live service.
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((HOST, PORT))
        listener.listen()
        sys.path.insert(0, str(ROOT))
        import uvicorn
        from fastapi import Request
        from starlette.responses import Response

        from frametrace import app

        app.UI = ui
        server_app = app.create_app(out / "desk")
        nonce = secrets.token_hex(24)
        gate = {"cli": None, "paths": set()}
        counts = Counter()

        @server_app.middleware("http")
        async def authorize(req: Request, call_next):
            # GET and browser/API plans require a private header. The unmodified CLI
            # gets a single slot bound to the next exact request body and sample ID.
            trusted = req.headers.get("x-ft-parity") == nonce
            source = "GET"
            if req.method == "POST" and req.url.path in gate["paths"]:
                if trusted:
                    source = "UI" if req.headers.get("origin") else "API"
                elif (
                    gate["cli"]
                    and req.url.path == gate["cli_path"]
                    and req.headers.get("content-length") == str(len(gate["cli"]))
                    and await req.body() == gate["cli"]
                ):
                    source = "CLI"
                    gate["cli"] = None
                else:
                    return Response(status_code=403)
            elif req.method != "GET" or not trusted:
                return Response(status_code=403)
            res = await call_next(req)
            counts[f"{source}_{res.status_code}"] += 1
            return res

        worker = uvicorn.Server(
            uvicorn.Config(
                server_app, log_level="warning", proxy_headers=False, ws="none"
            )
        )
        thread = threading.Thread(
            target=worker.run, kwargs={"sockets": [listener]}, daemon=True
        )
        thread.start()
        try:
            start = time.monotonic()
            while not worker.started:
                require(
                    thread.is_alive() and time.monotonic() - start < 100,
                    "isolated server did not start",
                )
                time.sleep(0.05)
            yield nonce, gate, counts
        finally:
            worker.should_exit = True
            thread.join(timeout=20)
            require(not thread.is_alive(), "isolated server did not stop")


def api(nonce, url, raw=None, expected=200):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=45)
    try:
        conn.request(
            "GET" if raw is None else "POST",
            url,
            raw,
            headers={
                "x-ft-parity": nonce,
                "content-type": "application/json",
                "x-frametrace": "local",
            },
        )
        response = conn.getresponse()
        require(
            response.status == expected,
            f"{url}: expected {expected}, got {response.status}",
        )
        return json.loads(response.read())
    finally:
        conn.close()


def cli(*args, code=0, data=None):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "frametrace.advisor.cli", *args],
        cwd=ROOT,
        input=data,
        capture_output=True,
        check=False,
        timeout=60,
    )
    require(
        result.returncode == code,
        f"CLI returned {result.returncode}, expected {code}: {result.stderr[:100]!r}",
    )
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ui", type=Path, default=ROOT / "client/release")
    parser.add_argument(
        "--playwright",
        type=Path,
        required=True,
        help="Preinstalled Node Playwright index.mjs",
    )
    parser.add_argument(
        "--chromium",
        type=Path,
        required=True,
        help="Local headless Chromium executable",
    )
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    ui = args.ui.resolve(strict=True)
    require(
        (ui / "index.html").is_file() and not out.is_relative_to(ROOT),
        "Use a built UI and a fresh out-of-tree output",
    )
    os.umask(0o077)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name in ("home", "tmp"):
        (out / name).mkdir()
    for name in list(os.environ):
        if name not in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "SystemRoot"):
            del os.environ[name]
    os.environ.update(
        HOME=str(out / "home"),
        TMPDIR=str(out / "tmp"),
        FT_DEMO_BUILDS="manual",
        FT_ADVISOR_EMBED="0",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        PYTHONUTF8="1",
    )
    with sandbox(out, ui) as (nonce, gate, counts):
        projects = api(nonce, "/api/projects")
        sample = next(x for x in projects if x["title"] == "逆流换热原理")
        pid, v = sample["pid"], sample["v"]
        require(v == 1 and len(projects) == 3, "expected only built-in samples")
        gate["paths"] = {f"/api/advisor/{pid}/{rev}/plan" for rev in (v, v + 1)}
        actions = api(nonce, "/api/advisor/catalog")["actions"]
        require(
            len({a["id"] for a in actions}) == len(actions) == 60,
            "unexpected action catalog",
        )
        write(out / "catalog.json", {"pid": pid, "v": v, "actions": actions})
        check = {
            "task": actions[0]["title"],
            "manual": [actions[0]["id"]],
            "inputs": {},
            "demo": False,
        }
        gate["cli_path"] = f"/api/advisor/{pid}/{v}/plan"
        gate["cli"] = encode(check)
        cli("-", "--project", pid, "--revision", str(v), code=3, data=gate["cli"])
        require(gate["cli"] is None, "private CLI could not reach planner")
        subprocess.run(
            [
                "node",
                str(Path(__file__).with_name("check_advisor_forms.mjs")),
                str(out),
                str(args.playwright.resolve(strict=True)),
                str(args.chromium.resolve(strict=True)),
            ],
            cwd=ROOT,
            env={**os.environ, "FT_PARITY_SESSION": nonce},
            check=True,
            timeout=1200,
        )
        compare(out, ui, pid, v, actions, nonce, gate, counts)


def compare(out, ui, pid, v, actions, nonce, gate, counts):
    from frametrace.advisor.catalog import manifest
    from frametrace.advisor.runner import hashes
    from frametrace.production import fingerprint

    catalog = manifest()["digest"]
    endpoint = f"/api/advisor/{pid}/{v}/plan"

    def command(slug, order, code, rev=v):
        export = out / (slug + ".cli.json")
        require(gate["cli"] is None, "CLI gate was not consumed")
        gate["cli_path"] = f"/api/advisor/{pid}/{rev}/plan"
        gate["cli"] = encode(json.loads(order.read_bytes()))
        text = cli(
            str(order),
            "--project",
            pid,
            "--revision",
            str(rev),
            "--export",
            str(export),
            code=code,
        )
        require(
            gate["cli"] is None,
            "CLI did not submit the exact work order to our workspace",
        )
        if not text:
            require(code != 0 and not export.exists(), "missing CLI output")
            return None
        report = get_json(export)
        public = json.loads(text)
        require(
            report["phase"] == "plan"
            and report["demo"] is False
            and report["pid"] == pid
            and report["revision"] == rev
            and public["actions"] == [s["id"] for s in report["plan"]["steps"]]
            and report["status"] == public["status"] == report["plan"]["status"],
            "bad CLI receipt",
        )
        return report["plan"]

    rows = []
    for i, action in enumerate(
        [*actions, next(a for a in actions if a["id"] == "plant_evidence")], 1
    ):
        slug = f"{i:02}"
        name = action["id"]
        form = get_json(out / (slug + ".form.json"))
        file = out / (slug + ".order.json")
        body = get_json(file)
        ref = json.loads(encode(action["example"]))
        if i == 61:
            ref["equipment"] = "QA-94"
            for source in ref["sources"]:
                source["equipment"] = ref["equipment"]
        require(
            form["id"] == name
            and body == form["order"]
            and body["task"] == action["title"]
            and body["inputs"] == {name: ref}
            and body["manual"] == [name]
            and body["demo"] is False,
            name + ": exported fields",
        )
        # Send a new request with reference values from the catalog. Integer-valued
        # inputs become integer JSON numbers in the browser, matching JavaScript.
        expected = json.loads(
            encode(ref),
            parse_float=lambda x: int(float(x)) if float(x).is_integer() else float(x),
        )
        plan = api(
            nonce,
            endpoint,
            encode(
                {
                    **body,
                    "task": action["title"],
                    "manual": [name],
                    "inputs": {name: expected},
                }
            ),
        )
        write(out / (slug + ".api.json"), plan)
        receipt = command(slug, file, 0)
        require(receipt == plan == form["plan"], name + ": plan mismatch")
        require(
            plan["context"]["catalog"] == catalog
            and plan["context"]["pid"] == pid
            and plan["context"]["v"] == v
            and plan["demo"] is False
            and plan["status"] == "matched"
            and [s["id"] for s in plan["steps"]] == [name]
            and plan["steps"][0]["missing"] == []
            and len(plan["token"]) == 64,
            name + ": plan scope",
        )
        empty = form["empty"]
        require(
            empty["status"] == "needs_input"
            and set(empty["steps"][0]["missing"]) == set(action["requires"]),
            name + ": missing fields",
        )
        rows.append(
            {
                "action": name,
                "title": action["title"],
                "domain": action["domain"],
                "case": "catalog" if i <= 60 else "edited",
                "fields": form["fields"],
                "elapsed_ms": form["elapsed_ms"],
                "order_sha256": digest(file.read_bytes()),
                "contract_sha256": fingerprint(action),
                "plan_sha256": fingerprint(plan),
                "token": plan["token"],
                "empty": empty["status"],
                "state": plan["status"],
                "cli_code": 0,
            }
        )
        print("parity", slug, name)
    original = next(row for row in rows if row["action"] == "plant_evidence")
    require(original["token"] != rows[-1]["token"], "input edit reused old token")
    file = out / "01.order.json"
    body = get_json(file)
    api(nonce, f"/api/advisor/{pid}/{v + 1}/plan", file.read_bytes(), 409)
    require(command("stale", file, 2, v + 1) is None, "stale revision accepted")
    wrong = out / "wrong.order.json"
    write(wrong, {**body, "manual": [actions[1]["id"]]})
    api(nonce, endpoint, wrong.read_bytes(), 422)
    require(command("wrong", wrong, 2) is None, "action swap accepted")
    missing = out / "missing.order.json"
    write(missing, {**body, "inputs": {}})
    plan = api(nonce, endpoint, missing.read_bytes())
    require(
        plan["status"] == "needs_input"
        and command("missing", missing, 3)
        == plan
        == get_json(out / "01.form.json")["empty"],
        "missing material differs by channel",
    )
    database = out / "desk/workspace.sqlite"
    source = next(i for i, a in enumerate(actions, 1) if a["id"] == "plant_photos")
    photo = out / f"{source:02}.order.json"
    h = next(hashes(get_json(photo)["inputs"]))
    with sqlite3.connect(database) as db:
        db.execute(
            "INSERT INTO rights_log(sha,scope,until,pid) VALUES(?,'撤回','',?)",
            (h, pid),
        )
    plan = api(nonce, endpoint, photo.read_bytes())
    require(
        plan["status"] == "blocked"
        and plan["token"] is None
        and not plan["steps"]
        and command("revoked", photo, 3) == plan,
        "withdrawal failed",
    )
    require(b"--project" in cli("--help"), "CLI help")
    before = counts.copy()
    cli(
        "-",
        "--project",
        pid,
        "--revision",
        str(v),
        code=2,
        data=b'{"task":"a","task":"b"}',
    )
    require(counts == before, "invalid CLI request reached planner")
    with sqlite3.connect(database) as db:
        require(
            db.execute("select count(*) from revision").fetchone() == (3,),
            "sample was changed",
        )
        for table in ("studio_run", "build"):
            if db.execute(
                "select 1 from sqlite_master where type='table' and name=?", (table,)
            ).fetchone():
                require(
                    db.execute("SELECT count(*) FROM " + table).fetchone() == (0,),
                    table + " was created",
                )
    require(
        counts["UI_200"] >= 124 and counts["API_200"] == 63 and counts["CLI_200"] == 64,
        "missing UI/API/CLI transport receipts",
    )
    report = {
        "checks": rows,
        "pid": pid,
        "revision": v,
        "catalog": catalog,
        "coverage": dict(Counter(x["domain"] for x in rows[:-1])),
        "catalog_fields": sum(x["fields"] for x in rows[:-1]),
        "transport": dict(counts),
        "browser": get_json(out / "browser.json"),
        "ui_entry_sha256": digest((ui / "index.html").read_bytes()),
        "negative": {
            "stale": 409,
            "mismatched_action": 422,
            "missing": "needs_input",
            "revoked": "blocked",
            "invalid_cli": 2,
        },
        "production_execution": False,
        "independent_acceptance": False,
    }
    write(out / "report.json", report)
    print(
        "60 actions + 1 changed order",
        report["catalog_fields"],
        "catalog fields",
        dict(counts),
    )


if __name__ == "__main__":
    main()
