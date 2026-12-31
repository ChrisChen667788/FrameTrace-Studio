"""Three real loopback HTTP endpoints; none connects to an external provider."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from frametrace import art_review as art

from .test_scene import scene, submissions


@pytest.fixture
def gateways(tmp_path, monkeypatch):
    state = {"fault": {}, "calls": [], "parallel": threading.Barrier(3, timeout=4)}
    servers = []
    conf = {}
    media = submissions()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["calls"].append(req)
            provider = req["provider"]
            assert self.server.provider == provider
            assert self.path == "/v1/frame-trace/image"
            assert req["key"] == self.headers["Idempotency-Key"]
            state["parallel"].wait()
            response = {
                k: req[k]
                for k in ("provider", "schema", "contract", "key", "model", "revision")
            }
            response.update(requestId="order-" + provider, image=media[provider])
            fault = state["fault"].get(provider)
            if fault in ("rate", "unavailable", "busy_after_acceptance"):
                # A gateway may return the same status before or after it sends
                # a paid request upstream. The client cannot infer acceptance.
                if fault == "busy_after_acceptance":
                    state["simulated_acceptance"] = req["key"]
                self.send_response(429 if fault == "rate" else 503)
                self.send_header("Retry-After", "0")
                self.send_header("X-Private", "synthetic-header-do-not-expose")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if fault == "disconnect":
                return
            if fault == "timeout":
                time.sleep(1.5)
                return
            if fault == "mismatch":
                response["contract"] = "a" * 64
            if fault == "no_receipt":
                response.pop("requestId")
            buf = json.dumps(response).encode()
            self.send_response(302 if fault == "redirect" else 200)
            if fault == "redirect":
                self.send_header("Location", "http://127.0.0.1:9000/mock")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(buf)))
            self.end_headers()
            self.wfile.write(buf)

        def log_message(self, *args):
            pass

    try:
        for n, provider in enumerate(media, 1):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            srv.provider = provider
            t = threading.Thread(target=srv.serve_forever, args=(0.025,), daemon=True)
            t.start()
            servers.append((srv, t))
            conf[provider] = {
                "port": srv.server_port,
                "model": f"fixture-{provider}",
                "maxCents": n,
                "revision": "v1",
                "timeoutS": 1,
            }
        path = tmp_path / "adapters.json"
        path.write_text(json.dumps(conf))
        monkeypatch.setenv("FT_ART_CONFIG", str(path))
        state.update(config=conf, file=path)
        yield state
    finally:
        for srv, t in servers:
            srv.shutdown()
            srv.server_close()
            t.join()


def approval(root, brief):
    p = art.plan(root, brief)
    assert p["ready"] and len(p["providers"]) == 3
    return dict(brief, approved=True, maxCents=p["maxCents"], planId=p["planId"])


def test_happy_path_parallel_idempotency(tmp_path, gateways):
    payload = approval(tmp_path, scene())
    assert payload["maxCents"] == 6 and gateways["calls"] == []
    charged = []
    confirmed = []

    def before_send(provider):
        charged.append(provider)
        return "key-" + provider

    def submit():
        return art.dispatch(
            tmp_path,
            payload,
            before_send=before_send,
            after_accept=lambda provider, receipt: confirmed.append(
                [provider, receipt]
            ),
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: submit(), range(3)))
    assert len({v["batch"] for v in results}) == 1
    assert sum(bool(v.get("reused")) for v in results) == 2
    receipt = submit()
    assert receipt["status"] == "review" and receipt["reused"]
    assert sorted(charged) == sorted(submissions())
    assert sorted(confirmed) == [[p, "order-" + p] for p in sorted(submissions())]
    assert len(gateways["calls"]) == 3
    brief = gateways["calls"][0]["brief"]
    assert brief["referenceSha256"] == art.plan(tmp_path, scene())["referenceSha256"]
    for req in gateways["calls"]:
        assert req["brief"] == brief and req["contract"] == receipt["contract"]
        assert req["reference"] == payload["reference"]
        assert req["key"] == "key-" + req["provider"]
    # Changing a model without a new distinct task does not create a new order.
    gateways["config"]["codex"]["model"] = "changed"
    gateways["file"].write_text(json.dumps(gateways["config"]))
    assert art.dispatch(tmp_path, approval(tmp_path, scene()))["reused"]
    assert len(gateways["calls"]) == 3


def test_approval_binds_project_scene_budget_and_config(tmp_path, gateways):
    p = approval(tmp_path, scene())
    for change in [
        {"approved": 1},
        {"prompt": "调换两个孔"},
        {"maxCents": 5},
        {"maxCents": 6.0},
        {"camera": "等距"},
        {"protected": []},
        {"planId": "wrong"},
    ]:
        with pytest.raises(ValueError):
            art.dispatch(tmp_path, dict(p, **change))
    with pytest.raises(ValueError):
        art.dispatch(tmp_path / "other", p)
    gateways["config"]["minimax"]["revision"] = "v2"
    gateways["file"].write_text(json.dumps(gateways["config"]))
    with pytest.raises(ValueError, match="重新预检"):
        art.dispatch(tmp_path, p)
    assert not gateways["calls"]


@pytest.mark.parametrize(
    "fault",
    [
        "disconnect",
        "timeout",
        "mismatch",
        "no_receipt",
        "redirect",
        "rate",
        "unavailable",
        "busy_after_acceptance",
    ],
)
def test_ambiguous_receipt_never_retried(tmp_path, gateways, fault):
    p = approval(tmp_path, scene())
    gateways["fault"]["seedream"] = fault
    ack = []
    result = art.dispatch(
        tmp_path, p, after_accept=lambda provider, _: ack.append(provider)
    )
    assert result["status"] == "blocked" and "未知" not in result["contract"]
    assert set(ack) == {"codex", "minimax"}
    assert any("禁止自动重投" in issue for issue in result["issues"])
    repeat = art.dispatch(tmp_path, p)
    assert repeat["reused"] and repeat["batch"] == result["batch"]
    assert len(gateways["calls"]) == 3
    assert "synthetic-header-do-not-expose" not in str(result)
    if fault in ("rate", "unavailable", "busy_after_acceptance"):
        assert any(("429" if fault == "rate" else "503") in x for x in repeat["issues"])
        assert ("simulated_acceptance" in gateways) == (
            fault == "busy_after_acceptance"
        )


def test_denied_gate_not_sent_or_leaked(tmp_path, gateways):
    def deny(provider):
        raise ValueError("connector private diagnostic")

    result = art.dispatch(tmp_path, approval(tmp_path, scene()), before_send=deny)
    assert result["status"] == "blocked" and "diagnostic" not in str(result)
    assert gateways["calls"] == []


def test_missing_model_and_invalid_config(tmp_path, gateways):
    conf = gateways["config"]
    conf.pop("minimax")
    gateways["file"].write_text(json.dumps(conf))
    assert not art.plan(tmp_path, scene())["ready"]
    conf["codex"]["url"] = "https://not-allowed.example"
    gateways["file"].write_text(json.dumps(conf))
    with pytest.raises(ValueError, match="配置|设置"):
        art.plan(tmp_path, scene())
    assert not gateways["calls"]


@pytest.mark.parametrize(
    "missing", ["disconnect", "rate", "unavailable", "busy_after_acceptance", False]
)
def test_workbench_ledger_with_loopback_adapters(tmp_path, gateways, missing):
    """The service result and the project's ledger must agree, including partial acceptance."""
    import sqlite3
    from contextlib import closing

    from frametrace.enterprise8 import meter
    from frametrace.enterprise8.runner import Directory
    from frametrace.projects import sample

    pid = "a" * 32
    root = tmp_path / pid / "art-review" / "1"
    with closing(sqlite3.connect(tmp_path / "workspace.sqlite")) as db, db:
        db.execute("CREATE TABLE revision(pid TEXT,v INTEGER,body TEXT)")
        db.execute(
            "INSERT INTO revision VALUES(?,1,?)",
            (pid, sample("flange").model_dump_json()),
        )
    store = Directory(tmp_path)
    if missing:
        gateways["fault"]["minimax"] = missing
    estimate = art.plan(root, scene())
    request = approval(root, scene())
    quotes = {r["id"]: r["maxCents"] for r in estimate["providers"]}
    record = meter.reserve_art(
        store,
        pid,
        1,
        scene_digest=estimate["contract"],
        round_no=1,
        authorization="loopback",
        quotes=quotes,
        cap=estimate["maxCents"],
        slots=3,
        plan_id=estimate["planId"],
    )
    hooks = meter.art_callbacks(store, pid, 1, record["batch_id"])
    result = art.dispatch(root, request, **hooks)
    assert result["status"] == ("blocked" if missing else "review")
    assert art.dispatch(root, request, **hooks)["reused"]
    assert len(gateways["calls"]) == 3
    for req in gateways["calls"]:
        assert req["key"] == record["orders"][req["provider"]]
    with store.tx() as db:
        rows = db.execute("SELECT bid, state, held, paid FROM ft8_cost").fetchall()
        assert len(rows) == 3
        for row in rows:
            ambiguous = missing and row["bid"] == record["orders"]["minimax"]
            assert row["state"] == ("受理未知" if ambiguous else "确认受理")
            assert row["paid"] == 0
        assert sum(row["held"] for row in rows) == 6


def test_director_preflight_grant_receipt_review_and_revocation(tmp_path, gateways):
    """Temporary project only. The three returned images are HTTP loopback fixtures."""
    import sqlite3
    from contextlib import closing

    from fastapi.testclient import TestClient

    from frametrace.app import create_app
    from frametrace.pipeline_registry import Registry
    from frametrace.projects import sample
    from frametrace.studio_ops.v102 import prepare

    from .test_scene import grades

    root = tmp_path / "studio"
    root.mkdir()
    pid = "c" * 32
    dbpath = root / "workspace.sqlite"
    with closing(sqlite3.connect(dbpath)) as db, db:
        db.execute(
            "create table revision(pid text,v integer,body text,reason text,saved text,primary key(pid,v))"
        )
        db.execute(
            "insert into revision values(?,1,?,'fixture','2026-01-01')",
            (pid, sample("flange").model_dump_json()),
        )
        prepare(db)
    prefix = f"/api/director/{pid}/1"
    headers = {"X-FrameTrace": "local"}
    with TestClient(create_app(root), headers=headers) as client:
        plan = client.post(prefix + "/plan", json=scene()).json()
        assert plan["ready"] and not plan["permission"]["allowed"]
        registry = Registry(root)
        registry.install([], revision=0, art_external=True)
        registry.save(pid, {"profile": "hybrid", "revision": 0, "catalog_revision": 1})
        plan = client.post(prefix + "/plan", json=scene()).json()
        assert plan["permission"]["allowed"]
        request = dict(
            scene(),
            planId=plan["planId"],
            fingerprint=plan["fingerprint"],
            maxCents=plan["maxCents"],
            approved=True,
            allowSharing=True,
        )
        assert client.post(prefix + "/dispatch", json=request).status_code == 422
        assert not gateways["calls"]

        def permission(status):
            with closing(sqlite3.connect(dbpath)) as db, db:
                db.execute(
                    "insert into rights_log(sha,scope,until,proof,pid) values(?,?,'2099-01-01','fixture',?)",
                    (plan["referenceSha256"], status, pid),
                )

        permission("允许展示")
        response = client.post(prefix + "/dispatch", json=request)
        assert response.status_code == 200, response.text[:500]
        batch = response.json()
        assert batch["status"] == "review"
        assert client.post(prefix + "/dispatch", json=request).json()["reused"]
        assert len(gateways["calls"]) == 3
        vote = {"batch": batch["batch"], "ratings": grades()}
        assert client.post(prefix + "/select", json=vote).json()["winner"] == "C"
        url = prefix + "/selected/" + batch["batch"]
        assert client.get(url).headers["content-type"] == "image/png"
        permission("撤回")
        assert client.get(url).status_code == 422
        assert client.get(prefix + "/latest").json()["last"] is None
        assert client.post(prefix + "/select", json=vote).status_code == 422
        assert client.post(prefix + "/dispatch", json=request).status_code == 422
        assert len(gateways["calls"]) == 3
