"""Offline fault injection only. No credentials or services are loaded."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import io
import json
import sqlite3
import threading
from urllib.error import HTTPError

import pytest

from frametrace.enterprise8 import ark, meter
from frametrace.enterprise8.runner import Directory
from frametrace.projects import sample

PID = "a" * 32
TASK = dict(order="J-1", title="测试", prompt="说明工序", authorization="A", round_no=3)
QUOTES = dict(codex=120, seedream=70, minimax=60)
BATCH = dict(
    scene_digest="a" * 64,
    round_no=2,
    authorization="auth",
    quotes=QUOTES,
    cap=500,
    slots=3,
)


@pytest.fixture
def store(tmp_path):
    with closing(sqlite3.connect(tmp_path / "workspace.sqlite")) as db, db:
        db.execute("create table revision(pid text,v int,body text)")
        db.execute(
            "insert into revision values(?,1,?)",
            (PID, sample("flange").model_dump_json()),
        )
    return Directory(tmp_path)


@pytest.fixture
def order(store):
    with store.tx() as db:
        db.execute("create table ft8_limit(pid text primary key,cap int,slots int)")
        db.execute(
            "create table ft8_cost(pid text,rev int,bid text,state text,held int,paid int,receipt text,primary key(pid,bid),unique(pid,receipt))"
        )
        db.execute("insert into ft8_limit values(?,500,3)", (PID,))
        db.execute(
            "insert into ft8_cost values(?,1,?,'预占',125,0,null)", (PID, TASK["order"])
        )
    preview = meter.prepare(store, PID, 1, TASK)
    assert preview["round_no"] == 3
    return dict(TASK, approval=preview["approval"])


def ack(method, path, body):
    assert method == "POST"
    return (
        {"id": "s-1"}
        if path == "/sessions"
        else {"data": [{"id": body["events"][0]["id"]}]}
    )


def event(n, eid, kind="agent.message", **values):
    return dict(
        type=kind,
        id=eid,
        processed_at=f"2026-12-27T03:00:{n:02d}Z",
        session_id="s-1",
        **values,
    )


def test_create_lost_then_exact_get(store, order):
    scope = store, PID, 1
    seen = []

    def create(method, path, body):
        assert method == "POST"
        seen.append(path)
        if path == "/sessions":
            raise TimeoutError
        return ack(method, path, body)

    for error in [TimeoutError, ValueError]:
        with pytest.raises(error):
            meter.submit(*scope, order, create)
    match = dict(id="s-1", **meter.payload(order)["create"])
    for data in ([], [match, dict(match, id="s-2")]):
        with pytest.raises(ValueError):
            meter.recover(*scope, "J-1", lambda *_: dict(data=data))
    assert meter.recover(*scope, "J-1", lambda *_: dict(data=[match])) == "created"
    assert meter.submit(*scope, order, create) == "accepted"
    assert seen == ["/sessions", "/sessions/s-1/events"]


def test_submit_unknown_no_replay_then_get(store, order):
    scope = store, PID, 1
    calls = []

    def transport(method, path, body):
        calls.append(path)
        if path == "/sessions":
            return {"id": "s-1"}
        raise TimeoutError

    with pytest.raises(TimeoutError):
        meter.submit(*scope, order, transport)
    for d in [order, dict(order, round_no=4), dict(order, prompt="改稿")]:
        with pytest.raises(ValueError):
            meter.submit(*scope, d, transport, retry_rejected=True)
    needle = meter.payload(order)["submit"]["events"][0]
    for items in (
        [],
        [dict(needle, id="other")],
        [dict(needle, content=[])],
        [dict(needle, session_id="s-2")],
    ):
        with pytest.raises(ValueError):
            meter.recover(*scope, "J-1", lambda *_: {"data": items})
    with store.tx() as db:
        assert meter.status(db, PID, "J-1")["held"] == 125
        assert ark.state(db, "J-1")[0] == "submit_unknown"

    def recover(method, path):
        assert method == "GET" and "types=user.message" in path
        if "page=" in path:
            return {"data": [needle]}
        return {"data": [dict(needle, id="other")], "next_page": "pg2"}

    assert meter.recover(*scope, "J-1", recover) == "accepted"
    assert (
        meter.recover(*scope, "J-1", lambda *_: pytest.fail("already accepted"))
        == "accepted"
    )
    with store.tx() as db:
        assert meter.status(db, PID, "J-1")["state"] == "确认受理"
        assert db.execute("select dispatch from bridge86").fetchone()[0] == "accepted"
        assert db.execute("select turn from ark_intent").fetchone()[0] == 3
    assert calls == ["/sessions", "/sessions/s-1/events"]


@pytest.mark.parametrize(
    "status,reason,safe",
    [
        (429, "QueueFull", True),
        (429, "RateLimitExceeded", True),
        (503, "QueuePaused", True),
        (503, "ServiceUnavailable", False),
        (429, "ServiceUnavailable", False),
        (503, "QueueFull", False),
        (503, None, False),
        (409, "ResourceConflict", False),
    ],
)
def test_only_explicit_rejections_can_retry(
    store, order, monkeypatch, status, reason, safe
):
    scope = store, PID, 1
    posted = []
    monkeypatch.setattr(ark.time, "time", lambda: 10000)

    def send(method, path, body):
        if path.endswith("/events"):
            posted.append(body)
            if len(posted) == 1:
                raise ark.ServiceError(status, reason, 19)
        return ack(method, path, body)

    with pytest.raises(ark.ServiceError):
        meter.submit(*scope, order, send)
    with pytest.raises(ValueError):
        meter.submit(*scope, order, send, retry_rejected=True)
    monkeypatch.setattr(ark.time, "time", lambda: 10030)
    with pytest.raises(ValueError):
        meter.submit(*scope, order, send)
    if safe:
        assert meter.submit(*scope, order, send, retry_rejected=True) == "accepted"
        assert len(posted) == 2 and posted[0] == posted[1]
    else:
        with pytest.raises(ValueError):
            meter.submit(*scope, order, send, retry_rejected=True)
        assert len(posted) == 1


@pytest.mark.parametrize("attempt", range(12))
def test_concurrent_duplicate_click(store, order, attempt):
    scope = store, PID, 1
    gate = threading.Barrier(8)
    paths = []

    def send(method, path, body):
        paths.append(path)
        return ack(method, path, body)

    def click(_):
        gate.wait(timeout=10)
        try:
            return meter.submit(*scope, order, send)
        except ValueError:
            return "blocked"

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(click, range(8)))
    assert paths == ["/sessions", "/sessions/s-1/events"]
    assert results.count("accepted") == 1
    with store.tx() as db:
        assert (
            db.execute(
                "select count(*) from ark_trace where stage='accepted'"
            ).fetchone()[0]
            == 1
        )


def test_round_filter_history_and_persistent_replay(store, order):
    scope = store, PID, 1
    meter.submit(*scope, order, ack)
    user = meter.payload(order)["submit"]["events"][0]["id"]
    old = event(1, "old", content=["https://exam.invalid/old.mp4"])
    pdf = event(
        5, "source", content=[dict(text="[来源](https://exam.invalid/f.PDF?x=3)")]
    )
    current = event(6, "clip", content=[])
    late = event(9, "late", content=["https://exam.invalid/later.mp4"])
    failed = event(
        10, "failed", "session.status_idle", stop_reason=dict(type="retries_exhausted")
    )
    events = [
        failed,
        late,
        event(8, "later", "user.message"),
        current,
        pdf,
        event(3, user, "user.message"),
        old,
    ]

    def history(method, path):
        assert method == "GET"
        if "page=" in path:
            return dict(data=events[3:])
        return dict(data=events[:4], next_page="n")

    first = meter.poll(*scope, "J-1", history)
    assert first["new"] == 7 and first["references"] == 1 and first["links"] == 0
    assert first["failed"] is False and first["anchored"] is True
    assert first["round_no"] == 3 and first["excluded"] == 4
    current["content"] = [
        {"type": "text", "text": "https://exam.invalid/show.mp4?token=private"}
    ]
    second = meter.poll(*scope, "J-1", history)
    assert second["changes"] == second["candidates"] == second["links"] == 1
    assert not second["accepted_media"]
    assert meter.poll(*scope, "J-1", history)["new"] == 0
    with store.tx() as db:
        assert "private" not in " ".join(db.iterdump())
        assert len(ark.history(db, "J-1", history)) == 7


def test_rejected_partial_pages_and_get_backoff(store, order):
    scope = store, PID, 1
    meter.submit(*scope, order, ack)
    hit = []
    pauses = []

    def get(method, path):
        hit.append(method)
        if len(hit) == 1:
            raise ark.ServiceError(429, "QueueFull", 12)
        return dict(
            data=[event(6, "unbound", content=["https://exam.invalid/clip.mp4"])]
        )

    snapshots = list(meter.watch(*scope, "J-1", get, 2, pauses.append))
    assert hit == ["GET", "GET"] and pauses == [12]
    assert snapshots[-1]["candidates"] == 0
    with pytest.raises(ValueError):
        meter.poll(
            *scope, "J-1", lambda *_: dict(data=[event(4, "incomplete")], next_page="n")
        )
    with store.tx() as db:
        assert db.execute("select count(*) from ft8_events").fetchone()[0] == 1


def test_service_error_redaction():
    src = json.dumps(
        dict(error=dict(code="QueuePaused", message="confidential", retry_after=45))
    ).encode()
    bad = HTTPError(
        "https://example.invalid",
        503,
        "private",
        {"Content-Type": "application/json"},
        io.BytesIO(src),
    )
    err = ark.service_error(bad)
    assert err.rejected and err.retry_after == 45 and "confidential" not in str(err)
    bad = HTTPError("https://example.invalid", 503, "private", {}, io.BytesIO(src))
    assert not ark.service_error(bad).rejected


def test_preview_and_approval_never_bypass(store, order):
    scope = store, PID, 1
    for field in ("prompt", "authorization", "approval"):
        with pytest.raises(ValueError):
            meter.submit(
                *scope, dict(order, **{field: "changed"}), lambda *_: pytest.fail()
            )
    with store.tx() as db:
        assert db.execute("select count(*) from ack").fetchone()[0] == 0
        assert meter.status(db, PID, "J-1")["state"] == "预占"


@pytest.mark.parametrize(
    "change",
    [
        dict(cap=249),
        dict(slots=2),
        dict(quotes={"codex": 1}),
        dict(quotes=dict(QUOTES, seedream=False)),
        dict(round_no=0),
        dict(scene_digest="not-digest"),
        dict(plan_id="not-digest"),
    ],
)
def test_art_rejects_incomplete_batch(store, change):
    with pytest.raises(ValueError):
        meter.reserve_art(store, PID, 1, **dict(BATCH, **change))
    with store.tx() as db:
        if db.execute("select 1 from sqlite_master where name='ft8_cost'").fetchone():
            assert db.execute("select count(*) from ft8_cost").fetchone()[0] == 0
            assert db.execute("select count(*) from ft8_limit").fetchone()[0] == 0


def test_art_limit_shared_with_original_orders(store, order):
    with pytest.raises(ValueError):
        meter.reserve_art(store, PID, 1, **BATCH)
    with store.tx() as db:
        assert db.execute("select count(*) from ft8_cost").fetchone()[0] == 1


def test_art_batch_three_concurrent_receipts_and_dual_review(store):
    scope = store, PID, 1
    first = meter.reserve_art(*scope, **BATCH)
    bid = first["batch_id"]
    assert first["held"] == 250 and first["remaining"] == 250
    assert meter.reserve_art(*scope, **BATCH)["duplicate"] is True
    callbacks = meter.art_callbacks(*scope, bid)

    def send(k):
        order = callbacks["before_send"](k)
        assert order == first["orders"][k]
        if k != "minimax":
            callbacks["after_accept"](k, "req-" + k)

    with ThreadPoolExecutor(3) as pool:
        list(pool.map(send, QUOTES))
    for k in QUOTES:
        with pytest.raises(ValueError):
            callbacks["before_send"](k)
    records = meter.art_status(*scope, bid)
    assert records["codex"]["state"] == "确认受理"
    assert records["minimax"]["state"] == "受理未知"
    with pytest.raises(ValueError):
        callbacks["after_accept"]("codex", "changed")
    callbacks["after_accept"]("codex", "req-codex")
    with store.tx() as db:
        summary = meter.summary(db, PID)
        assert summary["held"] == 250 and summary["paid"] == 0
        assert summary["unresolved_charges"] == 3 and summary["per_minute"] is None
        original = dict(
            order=first["orders"]["codex"],
            receipt="r1",
            operator="a",
            proof="proof",
            amount=104,
        )
        meter.reconcile(db, PID, 1, original)
        with pytest.raises(ValueError):
            meter.reconcile(db, PID, 1, original)
        for alias in ("A", "Ａ", "ａ"):
            with pytest.raises(ValueError, match="另一名复核员"):
                meter.reconcile(db, PID, 1, dict(original, operator=alias))
        meter.reconcile(db, PID, 1, dict(original, operator="b"))
    with store.tx() as db:
        summary = meter.summary(db, PID)
        assert summary["paid"] == 104 and summary["held"] == 130
        assert not summary["billing_complete"] and summary["per_minute"] is None
    with pytest.raises(ValueError):
        meter.reserve_art(*scope, **dict(BATCH, authorization="other"))
    with pytest.raises(ValueError):
        meter.reserve_art(*scope, **dict(BATCH, quotes=dict(QUOTES, seedream=1)))


def test_art_simultaneous_batches_one_wins(store):
    gate = threading.Barrier(6)

    def dispatch(i):
        gate.wait(timeout=10)
        try:
            return meter.reserve_art(
                store, PID, 1, **dict(BATCH, scene_digest=str(i) * 64)
            )
        except ValueError:
            return None

    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(dispatch, range(6)))
    assert sum(r is not None for r in results) == 1
    with store.tx() as db:
        assert db.execute("select count(*) from bridge86").fetchone()[0] == 3
        assert db.execute("select sum(held) from ft8_cost").fetchone()[0] == 250


def test_art_limits_and_mixed_quotes(store):
    scope = store, PID, 1
    assert meter.art_limits(store, PID) is None
    with pytest.raises(ValueError, match="零报价"):
        meter.reserve_art(*scope, **dict(BATCH, quotes=dict.fromkeys(QUOTES, 0)))
    assert meter.art_limits(store, PID) is None
    args = dict(BATCH, quotes=dict(QUOTES, codex=0), plan_id="a" * 64)
    with pytest.raises(ValueError):
        meter.reserve_art(*scope, **dict(args, slots=2))
    assert meter.art_limits(store, PID) is None
    result = meter.reserve_art(*scope, **args)
    assert meter.art_limits(store, PID) == (500, 3)
    assert meter.art_limits(store, "other") is None
    assert result["held"] == 130
    callback = meter.art_callbacks(*scope, result["batch_id"])
    callback["before_send"]("codex")
    with store.tx() as db:
        assert meter.summary(db, PID)["unknown_acceptance"] == 1
    callback["after_accept"]("codex", "req0")
    info = meter.art_status(*scope, result["batch_id"])["codex"]
    assert info["held"] == info["paid"] == 0 and info["receipt"] is None
    assert info["remote"] == "req0"
    with pytest.raises(ValueError):
        meter.reserve_art(*scope, **dict(args, plan_id="b" * 64))


def test_reclassify_after_missing_user_and_no_unrelated_links(store, order):
    scope = store, PID, 1
    meter.submit(*scope, order, ack)
    eid = meter.payload(order)["submit"]["events"][0]["id"]
    history = [event(6, "clip", content=["https://exam.invalid/clip.mp4"])]

    def lookup(*_):
        return dict(data=history)

    unverified = meter.poll(*scope, "J-1", lookup)
    assert not unverified["anchored"] and not unverified["candidates"]
    history.append(event(3, eid, "user.message"))
    refreshed = meter.poll(*scope, "J-1", lookup)
    assert refreshed["new"] == 1 and refreshed["links"] == 0
    with store.tx() as db:
        assert (
            db.execute("select category from ft8_events where eid='clip'").fetchone()[0]
            == "有候选待核"
        )
    history.append(event(5, "next", "user.message"))
    assert not meter.poll(*scope, "J-1", lookup)["candidates"]
    with store.tx() as db:
        assert (
            db.execute("select category from ft8_events where eid='clip'").fetchone()[0]
            == "非本轮"
        )


def test_submit_conflict_after_job_revision(store, order):
    scope = store, PID, 1
    with store.tx() as db:
        db.execute("insert into revision select pid,2,body from revision where v=1")
    with pytest.raises(ValueError):
        meter.submit(*scope, order, lambda *_: pytest.fail())
    with store.tx() as db:
        assert meter.status(db, PID, order["order"])["state"] == "预占"


def test_malformed_and_legacy_unresolved(store, order):
    scope = store, PID, 1

    def send(method, path, body):
        if path.endswith("/events"):
            return {"data": [{"id": "x", "session_id": "other"}]}
        return ack(method, path, body)

    with pytest.raises(ValueError):
        meter.submit(*scope, order, send)
    with store.tx() as db:
        db.execute("delete from ark_intent")
    with pytest.raises(ValueError, match="旧单"):
        meter.recover(*scope, order["order"], lambda *_: pytest.fail())
    with pytest.raises(ValueError):
        meter.submit(*scope, order, lambda *_: pytest.fail())


def test_no_cross_session_or_cross_order_receipt(store, order):
    scope = store, PID, 1
    with store.tx() as db:
        db.execute(
            "insert into ack values(?,?,?,?,?,?)",
            ("other", "different", 10, "accepted", "s-1", "evt"),
        )
    with pytest.raises(ValueError, match="已绑定"):
        meter.submit(*scope, order, ack)
    with store.tx() as db:
        assert ark.state(db, order["order"])[0] == "create_unknown"


def test_old_clip_link_refresh_remains_old():
    from frametrace.enterprise8.events import project

    old = event(1, "old", content=["internal"])
    new = event(7, "old", content=["https://ex.invalid/movie.mp4"])
    seen = list(project([old, new, event(4, "user", "user.message")], "s-1", {"user"}))
    assert not any(e["has_candidate"] for e in seen)
    assert all(e["scope"] == "other" for e in seen if e["eid"] == "old")


def test_old_clip_origin_survives_new_connection(store, order):
    scope = store, PID, 1
    meter.submit(*scope, order, ack)
    eid = meter.payload(order)["submit"]["events"][0]["id"]
    history = [event(4, eid, "user.message"), event(2, "clip", content=["internal"])]

    def lookup(*_):
        return dict(data=history)

    meter.poll(*scope, "J-1", lookup)
    history[-1] = event(6, "clip", content=["https://ex.invalid/movie.mp4"])
    updated = meter.poll(*scope, "J-1", lookup)
    assert updated["changes"] == 1 and not updated["candidates"]
    assert updated["links"] == 0 and updated["excluded"] == 1


def test_queue_acceptance_timestamps_and_no_budget_interference(store, order):
    scope = store, PID, 1

    def interrupted(*_):
        raise TimeoutError

    with pytest.raises(TimeoutError):
        meter.submit(*scope, order, interrupted)
    with store.tx() as db:
        assert (
            db.execute("select stage from ark_trace").fetchone()[0] == "create_unknown"
        )
        assert meter.summary(db, PID)["unknown_acceptance"] == 1
    with pytest.raises(ValueError):
        meter.recover(store, PID, 2, order["order"], lambda *_: pytest.fail())
    with pytest.raises(ValueError):
        meter.recover(store, "other", 1, order["order"], lambda *_: pytest.fail())


def test_only_unclaimed_art_hold_can_be_released(store):
    scope = store, PID, 1
    batch = meter.reserve_art(*scope, **BATCH)["batch_id"]
    callbacks = meter.art_callbacks(*scope, batch)
    callbacks["before_send"]("codex")
    callbacks["after_accept"]("codex", "order-accepted")
    callbacks["before_send"]("seedream")
    for invalid in ((store, PID, 2), (store, "other", 1)):
        with pytest.raises(ValueError):
            meter.release_unsent(*invalid, batch)
    assert meter.release_unsent(*scope, batch) == QUOTES["minimax"]
    assert meter.release_unsent(*scope, batch) == 0
    rows = meter.art_status(*scope, batch)
    assert rows["codex"]["state"] == "确认受理" and rows["codex"]["held"] == 120
    assert rows["seedream"]["state"] == "受理未知" and rows["seedream"]["held"] == 70
    cancelled = rows["minimax"]
    assert cancelled["dispatch"] == "art_released" and cancelled["held"] == 0
    assert cancelled["state"] == "未发送已释放" and cancelled["receipt"] is None
    with pytest.raises(ValueError):
        callbacks["before_send"]("minimax")
    with pytest.raises(ValueError):
        callbacks["after_accept"]("minimax", "unexpected")
    with store.tx() as db:
        summary = meter.summary(db, PID)
        assert summary["unsent"] == 1
        assert summary["pending"] == summary["unresolved_charges"] == 2
        assert summary["held"] == 190 and not summary["billing_complete"]


def test_claim_and_release_never_both_succeed(store):
    scope = store, PID, 1
    batch = meter.reserve_art(*scope, **BATCH)["batch_id"]
    callback = meter.art_callbacks(*scope, batch)["before_send"]
    gate = threading.Barrier(4, timeout=10)

    def contend(provider):
        gate.wait()
        if provider is None:
            return meter.release_unsent(*scope, batch)
        try:
            return callback(provider)
        except ValueError:
            return None

    with ThreadPoolExecutor(4) as pool:
        released, *bids = list(pool.map(contend, [None, *QUOTES]))
    records = meter.art_status(*scope, batch)
    assert released + sum(r["held"] for r in records.values()) == sum(QUOTES.values())
    for provider, bid in zip(QUOTES, bids, strict=True):
        row = records[provider]
        if bid:
            assert row["bid"] == bid and row["state"] == "受理未知"
            assert row["held"] == QUOTES[provider]
        else:
            assert row["dispatch"] == "art_released" and row["held"] == 0


def test_awaiting_statement_review_never_automatically_released(store):
    scope = store, PID, 1
    batch = meter.reserve_art(*scope, **BATCH)
    with store.tx() as db:
        meter.reconcile(
            db,
            PID,
            1,
            {
                "order": batch["orders"]["seedream"],
                "operator": "a",
                "receipt": "no-charge",
                "proof": "synthetic",
                "amount": 0,
            },
        )
    assert meter.release_unsent(*scope, batch["batch_id"]) == 180
    rows = meter.art_status(*scope, batch["batch_id"])
    assert rows["seedream"]["state"] == "争议冻结" and rows["seedream"]["held"] == 70
