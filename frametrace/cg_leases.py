"""Single-host CPU work handoff. No launch, render-queue edits or video sign-off."""

import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from hashlib import sha256

from .cg_field import require
from .cg_render import FPS, LENGTH, PRESETS, digest

HASH = r"[a-f0-9]{64}"
DATABASE = "handoff.sqlite3"


def _worker(worker):
    require(
        isinstance(worker, str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", worker),
        "Invalid worker",
    )


def _seconds(ttl):
    require(type(ttl) is int and 1 <= ttl <= 86400, "Invalid TTL")
    return ttl * 10**9


def timeline_plan(timeline, step):
    from .cg_timeline import cuts, fingerprint, render_ranges

    data = {k: v for k, v in timeline.items() if k != "timeline"}
    require(
        timeline["timeline"] == fingerprint(data) and data["schema"] == "ft-timeline/1",
        "Timeline changed",
    )
    n = len(data["sources"])
    require(
        1 <= n <= 100000
        and not data["uncertain"]
        and len(data["edges"]) == n + 1
        and all(type(v) is int for v in data["edges"])
        and data["edges"][0] == 0
        and all(data["edges"][i] < data["edges"][i + 1] for i in range(n)),
        "Unresolved timestamps",
    )
    rows, sources = cuts(
        [{k: v for k, v in row.items() if k != "end"} for row in timeline["shots"]], n
    )
    require(rows == data["shots"] and sources == data["sources"], "Shot map changed")
    params = {
        "schema": 2,
        "timeline": timeline,
        "step": step,
        "ranges": list(render_ranges(timeline, step)),
    }
    return params | {"job": digest(params)}


def _ranges(plan):
    if plan["schema"] == 3:
        from tools.cg_dispatch import validate

        return validate(plan)
    if plan["schema"] == 2:
        original = timeline_plan(plan["timeline"], plan["step"])
        require(
            plan == original and digest(plan) == digest(original),
            "Timeline handoff changed",
        )
        return original["ranges"]
    config = {k: v for k, v in plan.items() if k != "job"}
    require(
        plan["job"] == digest(config)
        and config["schema"] == 1
        and config["fps"] == FPS
        and PRESETS.get(plan["preset"]) == (config["width"], config["spp"])
        and all(
            re.fullmatch(HASH, config[k]) for k in ("blend", "map", "physics", "driver")
        ),
        "Invalid render plan or digest",
    )
    ranges = plan["ranges"]
    require(isinstance(ranges, list) and 1 <= len(ranges) <= LENGTH, "Missing ranges")
    prev = None
    for first, last in ranges:
        require(
            type(first) is type(last) is int
            and 1 <= first <= last <= LENGTH
            and last - first < 24
            and (first - 1) // 240 == (last - 1) // 240
            and (prev is None or prev + 1 == first),
            "Noncontiguous, duplicate or cross-cut shard",
        )
        prev = last
    return ranges


def initialize(folder, plan):
    spans = _ranges(plan)
    folder.mkdir(mode=0o700)
    (folder / "incoming").mkdir(mode=0o700)
    db = sqlite3.connect(folder / DATABASE)
    try:
        with db:
            db.execute("CREATE TABLE job(id TEXT PRIMARY KEY, clock INTEGER NOT NULL)")
            db.execute("""CREATE TABLE parts(
                first INTEGER PRIMARY KEY, last INTEGER NOT NULL,
                attempt INTEGER NOT NULL DEFAULT 0,
                worker TEXT, token TEXT UNIQUE, until_ns INTEGER, sha TEXT)""")
            db.execute("INSERT INTO job VALUES(?,0)", (plan["job"],))
            db.execute("CREATE TABLE spec(content TEXT NOT NULL)")
            db.execute(
                "INSERT INTO spec VALUES(?)", (json.dumps(plan, allow_nan=False),)
            )
            db.executemany("INSERT INTO parts(first,last) VALUES(?,?)", spans)
    finally:
        db.close()
    return {"job": plan["job"], "shards": len(spans)}


def bind_legacy(folder, plan):
    """Attach a known pinned plan to an idle legacy queue in a single transaction."""
    require(plan.get("schema") == 1, "Original plan required")
    spans = _ranges(plan)
    path = folder / DATABASE
    require(
        not folder.is_symlink() and not path.is_symlink() and path.is_file(),
        "Missing queue database",
    )
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=10)
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            require(
                not db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='spec'"
                ).fetchone(),
                "Queue already bound",
            )
            require(
                db.execute("SELECT id FROM job").fetchall() == [(plan["job"],)],
                "Original plan mismatch",
            )
            rows = db.execute(
                "SELECT first,last,until_ns FROM parts ORDER BY first"
            ).fetchall()
            require(
                [[a, b] for a, b, _ in rows] == spans
                and all(u is None for _, _, u in rows),
                "Boundary mismatch or pending worker",
            )
            db.execute("CREATE TABLE spec(content TEXT NOT NULL)")
            db.execute(
                "INSERT INTO spec VALUES(?)", (json.dumps(plan, allow_nan=False),)
            )
    finally:
        db.close()
    return {"job": plan["job"], "bound": len(spans), "signed_off": False}


@contextmanager
def _transaction(folder):
    path = folder / DATABASE
    require(path.is_file() and not path.is_symlink(), "Missing queue database")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            # Compare time after taking the writer lock, including on late retries.
            db.execute("BEGIN IMMEDIATE")
            job, prior = db.execute("SELECT id,clock FROM job").fetchone()
            require(
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='spec'"
                ).fetchone(),
                "Legacy queue requires bind-legacy with original plan",
            )
            configs = db.execute("SELECT content FROM spec").fetchall()
            require(len(configs) == 1, "Queue plan missing or duplicated")
            stored = json.loads(configs[0][0])
            require(
                stored["job"] == job
                and digest({k: v for k, v in stored.items() if k != "job"}) == job,
                "Job binding changed",
            )
            spans = [
                list(r)
                for r in db.execute("SELECT first,last FROM parts ORDER BY first")
            ]
            require(spans == stored["ranges"], "Queue boundaries changed")
            now = time.time_ns()
            require(now >= prior, "Local clock moved backwards")
            db.execute("UPDATE job SET clock=?", (now,))
            db.execute(
                """UPDATE parts SET worker=NULL,token=NULL,until_ns=NULL
                        WHERE sha IS NULL AND until_ns<=?""",
                (now,),
            )
            yield db, job, now
    finally:
        db.close()


def claim(folder, worker, ttl):
    _worker(worker)
    duration = _seconds(ttl)
    with _transaction(folder) as (db, job, now):
        row = db.execute(
            "SELECT first,last,attempt FROM parts WHERE token IS NULL ORDER BY first LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        first, last, attempt = row
        token = uuid.uuid4().hex
        db.execute(
            "UPDATE parts SET worker=?,token=?,until_ns=?,attempt=attempt+1 WHERE first=?",
            (worker, token, now + duration, first),
        )
        plan = json.loads(db.execute("SELECT content FROM spec").fetchone()[0])
        info = {}
        if plan["schema"] == 2:
            tl = plan["timeline"]
            shot = next(
                row for row in tl["shots"] if row["start"] <= first <= row["end"]
            )
            info = {
                "timeline": tl["timeline"],
                "media": tl["media"],
                "unit": tl["unit"],
                "edges": tl["edges"][first - 1 : last + 1],
                "sources": tl["sources"][first - 1 : last],
                "camera": shot.get("camera"),
                "layer": shot.get("layer"),
            }
        return {
            **info,
            "job": job,
            "first": first,
            "last": last,
            "attempt": attempt + 1,
            "worker": worker,
            "token": token,
            "until_ns": now + duration,
            "upload": f"incoming/{token}.bin",
        }


def renew(folder, worker, token, ttl):
    _worker(worker)
    duration = _seconds(ttl)
    with _transaction(folder) as (db, _, now):
        row = _current(db, worker, token)
        require(row["sha"] is None, "Already received")
        until = max(row["until_ns"], now + duration)
        db.execute("UPDATE parts SET until_ns=? WHERE token=?", (until, token))
        return {"until_ns": until}


def release(folder, worker, token):
    _worker(worker)
    with _transaction(folder) as (db, _, _now):
        row = _current(db, worker, token)
        require(row["sha"] is None, "Already received")
        db.execute(
            "UPDATE parts SET worker=NULL,token=NULL,until_ns=NULL WHERE token=?",
            (token,),
        )
        return {"released": [row["first"], row["last"]]}


def _current(db, worker, token):
    row = db.execute(
        "SELECT * FROM parts WHERE worker=? AND token=?", (worker, token)
    ).fetchone()
    require(row is not None, "Expired, reassigned or foreign lease")
    return row


def _artifact(folder, token, expected):
    require(
        isinstance(token, str)
        and re.fullmatch(r"[a-f0-9]{32}", token)
        and isinstance(expected, str)
        and re.fullmatch(HASH, expected),
        "Invalid token or digest",
    )
    path = folder / "incoming" / f"{token}.bin"
    require(
        not path.parent.is_symlink()
        and not path.is_symlink()
        and path.is_file()
        and path.stat().st_size > 0,
        "Missing shard",
    )
    stat = path.stat()
    content = sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024**2), b""):
            content.update(chunk)
    require(
        content.hexdigest() == expected and _version(stat) == _version(path.stat()),
        "Shard changed or transfer digest differs",
    )
    return path, _version(stat)


def _version(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def receive(folder, worker, token, expected):
    _worker(worker)
    # Hash outside the writer transaction. Recheck expiry and file version after.
    path, stamp = _artifact(folder, token, expected)
    with _transaction(folder) as (db, job, _now):
        require(
            json.loads(db.execute("SELECT content FROM spec").fetchone()[0])["schema"]
            != 3,
            "Use cg_dispatch accept for native EXR",
        )
        row = _current(db, worker, token)
        require(
            row["sha"] in (None, expected)
            and not path.is_symlink()
            and stamp == _version(path.stat()),
            "Conflicting retransmission",
        )
        db.execute(
            "UPDATE parts SET sha=?,until_ns=NULL WHERE token=?", (expected, token)
        )
        return {
            "job": job,
            "received": [row["first"], row["last"]],
            "repeated": row["sha"] is not None,
            "sha256": expected,
            "signed_off": False,
        }


def status(folder, verify=False):
    with _transaction(folder) as (db, job, _now):
        spec = json.loads(db.execute("SELECT content FROM spec").fetchone()[0])
        rows = list(db.execute("SELECT * FROM parts ORDER BY first"))
    done = [r for r in rows if r["sha"] is not None]
    if verify:
        for row in done:
            if spec["schema"] == 3:
                from tools.cg_dispatch import verify_received

                verify_received(folder, spec, row)
            else:
                _artifact(folder, row["token"], row["sha"])
    return {
        "job": job,
        "available": sum(r["token"] is None for r in rows),
        "active": sum(r["until_ns"] is not None for r in rows),
        "retried": sum(max(0, r["attempt"] - 1) for r in rows),
        "received": len(done),
        "received_frames": sum(r["last"] - r["first"] + 1 for r in done),
        "rechecked": len(done) if verify else 0,
        "signed_off": False,
    }
