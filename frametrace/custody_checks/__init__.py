"""Anonymous, transient policy rehearsals for historical handoff work orders."""

import base64
import copy
import secrets
import sqlite3
from contextlib import closing

from ..advisor.cases_core import integer, items, need, token
from ..bank_review.core import bounded, code, decode, fields
from . import engine, offline

WORK = {22, 23, 133, 134, 136, 153, 154, 155, 156, 157, 158, 159, 160, 182}
MEMBERS = {
    "writer": "maker",
    "owner": "owner",
    "engineer": "engineering",
    "artist": "appearance",
    "node1": "worker",
    "node2": "worker",
}


def run(n: int, data: dict) -> dict:
    """No real sessions, links, files, receipts, external services, or outgoing bytes."""
    need(type(n) is int and n in WORK, "未登记的移交演练")
    try:
        bounded(data)
        fields(data, "object events")
        events = items(data["events"], 128)
        original = decode(data["object"])
        need(
            sum(len(row.get("body", "")) for row in events) <= 4 * 1024**2, "请分批复核"
        )
        rows = []
        blocked = []
        with closing(sqlite3.connect(":memory:")) as db:
            engine.initialize(db)
            engine.create(db, "demo", "local", MEMBERS, original)
            for i, entry in enumerate(events, 1):
                event = dict(entry)
                actor = token(event.pop("actor"))
                epoch = integer(event.pop("epoch", 1), 1)
                now = integer(event.pop("at"), 1)
                session = engine.Session("demo", "local", actor, epoch)
                try:
                    result = engine.execute(db, session, event, now)
                except engine.Denied:
                    blocked.append({"step": i, "issue": "拒绝本次演练操作"})
                    rows.append({"state": "denied"})
                    continue
                if "bytes" in result and type(result["bytes"]) is bytes:
                    raw = result.pop("bytes")
                    result.update(length=len(raw), chunk_sha=code(raw))
                    if n == 160 and raw == original and result["state"] == "complete":
                        grant = {
                            "revision": result["revision"],
                            "sha": code(raw),
                            "from": now,
                            "until": now + 60,
                        }
                        key = secrets.token_bytes(32)
                        blob = offline.seal(key, session, "desktop", grant, raw)
                        reopened = offline.read(
                            key,
                            session,
                            "desktop",
                            grant,
                            blob,
                            now,
                            last_seen=now,
                            revoked=False,
                        )
                        result.update(cache_sha=code(reopened), readonly=True)
                rows.append(result)
            allowed, attempts = db.execute(
                "SELECT SUM(allowed),COUNT(*) FROM custody_audit"
            ).fetchone()
            return {
                "state": "review" if blocked else "rehearsal",
                "issues": blocked,
                "events": rows,
                "audit": {
                    "attempts": attempts,
                    "allowed": allowed,
                    "denied": attempts - allowed,
                },
                "notice": "仅对请求中的匿名样本演练，身份未认证，未签发或传输真实资料",
                "manufacturing_authorized": False,
                "independent_acceptance": False,
            }
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        OverflowError,
        UnicodeError,
        RecursionError,
    ) as exc:
        raise ValueError("演练字段缺失或格式异常") from exc


def examples() -> dict[int, dict]:
    def b64(body):
        return base64.b64encode(body).decode()

    raw = b"private course example"
    h = code(raw)
    target = {"revision": 1, "sha": h}

    def step(actor, op, **extra):
        return {"actor": actor, "op": op, **extra}

    submit = step("writer", "submit", **target)
    engineering = step(
        "engineer", "review", **target, severity="none", evidence=code(b"eng")
    )
    appearance = step(
        "artist", "review", **target, severity="none", evidence=code(b"art")
    )
    release = step("owner", "release", **target, evidence=code(b"approval"))
    withdraw = step("owner", "withdraw", **target)
    approve = [submit, engineering, appearance, release]
    issue = step(
        "owner", "issue", **target, ticket="copy1", recipient="writer", expires=120
    )
    read = step("writer", "read", ticket="copy1", offset=0, count=128)
    edit = step("writer", "edit", **target, body=b64(b"revision 2"))
    queue = step("writer", "queue", **target, job="J")
    assign = step("owner", "assign", job="J", worker="node1", expires=4)
    result = step("node1", "result", sha=h, job="J", seq=1, body=b64(b"frame data"))
    history = step("writer", "history")
    proposal = step(
        "writer", "proposal", **target, window="A", nonce="N", body=edit["body"]
    )
    confirm = step(
        "writer", "confirm", window="A", nonce="N", preview_sha=code(b"revision 2")
    )

    def acknowledgement(actor, op):
        return step(actor, op, ticket="copy1", evidence=code(op.encode()))

    scenarios = {
        22: [*approve, issue, {**read, "count": 3}, withdraw, {**read, "offset": 3}],
        23: [
            *approve,
            issue,
            read,
            withdraw,
            acknowledgement("owner", "notify"),
            acknowledgement("owner", "lost"),
            acknowledgement("writer", "receipt"),
        ],
        133: [submit, {**engineering, "severity": "major"}, appearance, release],
        134: [
            submit,
            step("artist", "return", **target),
            *approve,
            withdraw,
            step("owner", "reopen", **target),
        ],
        136: [*approve, issue, edit, read, {**edit, "body": b64(b"fork")}],
        153: [history, edit, history],
        154: [history, step("owner", "disable", recipient="writer"), history],
        155: [
            step("owner", "invite", recipient="guest", role="maker", expires=120),
            step("guest", "accept"),
            step("guest", "note", **target, frame=22, note="N1"),
            edit,
            {**edit, "actor": "guest", "body": b64(b"alternative")},
            history,
        ],
        156: [queue, assign, result, result],
        157: [submit, engineering, release, appearance, release],
        158: [
            queue,
            assign,
            history,
            {**assign, "worker": "node2", "expires": 120},
            result,
            {**result, "actor": "node2", "seq": 2},
        ],
        159: [
            submit,
            {**release, "actor": "writer"},
            {**engineering, "actor": "node1"},
            engineering,
            appearance,
            release,
        ],
        160: [*approve, issue, read],
        182: [history, proposal, {**confirm, "window": "B"}, confirm, confirm, history],
    }
    return {
        k: {
            "object": b64(raw),
            "events": [copy.deepcopy({**e, "at": i}) for i, e in enumerate(steps, 1)],
        }
        for k, steps in scenarios.items()
    }
