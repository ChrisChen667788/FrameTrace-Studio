"""Single-host pilot. SQLite leases make completed chunks reusable after worker loss."""

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import ImageDraw

from ..advisor.datafilm import (
    boolean,
    check,
    code,
    digest,
    film_budget,
    index,
    integer,
)
from ..power_review.common import artifact, binary, pixels, png, sha256


class Queue:
    """Caller supplies a trusted local DB, never a user-supplied path from JSON."""

    def __init__(self, db):
        self.db = db
        db.executescript("""
        CREATE TABLE IF NOT EXISTS work(
          job TEXT,frame INTEGER,lease TEXT,expiry INTEGER,stopped INTEGER DEFAULT 0,
          checksum TEXT,body BLOB,PRIMARY KEY(job,frame));
        CREATE TABLE IF NOT EXISTS runs(
          job TEXT,frame INTEGER,node TEXT,lease TEXT UNIQUE,result TEXT);
        """)

    def begin(self, job, count):
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO work(job,frame) VALUES (?,?)",
                ((job, i) for i in range(count)),
            )
            check(
                self.db.execute(
                    "SELECT count(*) FROM work WHERE job=?", (job,)
                ).fetchone()[0]
                == count,
                "分片数量变化",
            )

    def lease(self, job, frame, node, now, ttl):
        import uuid

        token = uuid.uuid4().hex
        with self.db:
            changed = self.db.execute(
                """UPDATE work SET lease=?,expiry=? WHERE job=? AND frame=? AND stopped=0
                AND body IS NULL AND (lease IS NULL OR expiry<=?)""",
                (token, now + integer(ttl, 1), job, frame, now),
            ).rowcount
            if changed:
                self.db.execute(
                    "UPDATE runs SET result='expired' WHERE job=? AND frame=? AND result='running'",
                    (job, frame),
                )
                self.db.execute(
                    "INSERT INTO runs VALUES (?,?,?,?,'running')",
                    (job, frame, node, token),
                )
                return token

    def cancel(self, job):
        with self.db:
            self.db.execute(
                "UPDATE work SET stopped=1,lease=NULL WHERE job=? AND body IS NULL",
                (job,),
            )
            self.db.execute(
                "UPDATE runs SET result='cancelled' WHERE job=? AND result='running'",
                (job,),
            )

    def resume(self, job):
        with self.db:
            self.db.execute("UPDATE work SET stopped=0 WHERE job=?", (job,))

    def finish(self, job, frame, token, at, body):
        check(bool(token), "缺少租约")
        pixels(body)
        with self.db:
            ok = self.db.execute(
                """UPDATE work SET checksum=?,body=?,lease=NULL WHERE job=? AND frame=? AND lease=?
                AND stopped=0 AND expiry>? AND body IS NULL""",
                (sha256(body), body, job, frame, token, at),
            ).rowcount
            if ok:
                self.db.execute(
                    "UPDATE runs SET result='complete' WHERE lease=?", (token,)
                )
            return bool(ok)

    def snapshot(self, job):
        result = {}
        with self.db:
            for i, h, body in self.db.execute(
                "SELECT frame,checksum,body FROM work WHERE job=? AND body IS NOT NULL ORDER BY frame",
                (job,),
            ):
                if h == sha256(body):
                    result[i] = h
                else:
                    self.db.execute(
                        "UPDATE work SET body=NULL,checksum=NULL WHERE job=? AND frame=? AND checksum=?",
                        (job, i, h),
                    )
        return result


def render(image, i, n):
    frame = image.copy()
    x = round((frame.width - 1) * i / max(1, n - 1))
    ImageDraw.Draw(frame).line(
        (x, 0, x, image.height - 1), fill=(255, 103, 70), width=1
    )
    return png(frame)


def pilot(d):
    count = integer(d["frames"], 3, 240)
    base = pixels(binary(d["plate"]))
    check(base.width * base.height * count <= 8_000_000, "请缩小试算代理")
    job = digest([d["plate"], count, code(d["revision"]), "pilot/1"])
    nodes = index(d["nodes"], hi=8)
    timing = []
    sizes = []
    for i in (0, count // 2, count - 1):
        start = perf_counter()
        sample = render(base, i, count)
        timing.append(max(0.0001, perf_counter() - start))
        sizes.append(len(sample))
    sampled = max(sizes)
    conflicts = []
    active = []
    quotes = {}
    skipped = {}
    with (
        TemporaryDirectory() as tmp,
        closing(sqlite3.connect(Path(tmp) / "pilot.db")) as db,
    ):
        free = shutil.disk_usage(tmp).free
        conservative = max(sampled, 4 * base.width * base.height + 16384)
        for k, r in nodes.items():
            readonly = boolean(r["readonly"])
            if "disconnect" in r:
                integer(r["disconnect"], 0, count - 1)
            node = dict(
                r["limits"],
                frame_seconds=timing,
                frame_bytes=conservative,
                frames=count,
            )
            node["free_bytes"] = min(free, integer(node["free_bytes"], 0, 10**16))
            budget = film_budget(node)
            if (
                integer(r["pending"]) >= integer(r["capacity"], 1)
                or readonly
                or not budget["ok"]
                or budget["batch"] < count
            ):
                skipped[k] = budget.get("issues") or ["只读卷、队列已满或断点容量不足"]
                continue
            quotes[k] = integer(r["micros_per_frame"])
            active.append(k)
        if not active:
            conflicts.append("无可写且容量充足的执行节点")
        limit = integer(d["budget_micros"])
        if boolean(d["locked"]):
            conflicts.append("修订锁定")
        quote = max(quotes.values(), default=0) * count
        if quote > limit:
            conflicts.append("预算不足")
        queue = Queue(db)
        queue.begin(job, count)
        events = []
        reuse = 0
        total = failed = 0
        spent = 0
        if not conflicts:
            for i in range(count):
                now = i * len(nodes)
                while active:
                    k = active[i % len(active)]
                    token = queue.lease(job, i, k, now, 1)
                    check(token, "申请租约失败")
                    tick = perf_counter()
                    data = render(base, i, count)
                    elapsed = perf_counter() - tick
                    total += elapsed
                    if i == nodes[k].get("disconnect"):
                        failed += elapsed
                        events.append([i, k, "injected_disconnect"])
                        active.remove(k)
                        now += 1
                        check(
                            not queue.finish(job, i, token, now, data), "过期回片未拦截"
                        )
                        continue
                    check(queue.finish(job, i, token, now, data), "回片异常")
                    spent += quotes[k]
                    events.append([i, k, "complete"])
                    break
                if not active:
                    conflicts.append("节点均已离线")
                    break
            reuse = len(queue.snapshot(job))
        snapshot = queue.snapshot(job)
        missing = sorted(set(range(count)) - snapshot.keys())
        if missing and not conflicts:
            conflicts.append("分片损坏或缺失")
        artifacts = [] if missing else [artifact("pilot-final.png", "image/png", data)]
        return {
            "issues": conflicts,
            "job": job,
            "skipped": skipped,
            "frames": snapshot,
            "missing": missing,
            "events": events,
            "artifacts": artifacts,
            "forecast_seconds": timing[0] + sum(timing[1:]) / 2 * (count - 1),
            "machine_seconds": total,
            "failed_seconds": failed,
            "operator_minutes": None,
            "actual_charge": None,
            "max_micros": quote,
            "completed_micros": spent,
            "available_checkpoints": reuse,
            "physical_hosts": 1,
        }
