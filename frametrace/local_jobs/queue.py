"""SQLite-backed scheduling for offline project operators. Only leases authorize commits."""

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from PIL import Image
from pypdf.errors import PyPdfError

from ..pipeline_registry.guard import digest, need
from ..runtime_next.common import name, number
from ..runtime_next.graph import _timestamp
from ..runtime_next.privacy import CLOCKS, review
from . import media
from .storage import Store, atomic

EXT = {"pages": ".pdf", "frame": ".png", "encode": ".mp4"}


def slots(local, zone, fold, days):
    """One occurrence per local calendar day. Reject gaps, don't normalize them by accident."""
    number(days, 1, 366)
    if not local:
        need(days == 1 and zone == "UTC" and fold == 0, "周期必须指定起始时间")
        return [0]
    start = datetime.strptime(local, "%Y-%m-%d %H:%M")
    due = []
    for offset in range(days):
        now = (start + timedelta(days=offset)).strftime("%Y-%m-%d %H:%M")
        date = _timestamp(
            {"local": now, "zone": zone, "fold": fold if not offset else 0}
        )
        due.append(int(datetime.fromisoformat(date).timestamp()))
    return due


def fault(error):
    if isinstance(error, (TimeoutError, subprocess.TimeoutExpired)):
        return "timeout"
    if isinstance(error, PermissionError):
        return "denied"
    if isinstance(error, FileNotFoundError):
        return "offline"
    if isinstance(error, InterruptedError):
        return "interrupted"
    if isinstance(error, OSError):
        return "quota" if error.errno == 28 else "io"
    if isinstance(error, subprocess.CalledProcessError):
        return "codec"
    return "decode"


def identity(job):
    return {
        "revision": job["revision"],
        "prefs": job["prefs"],
        "source": json.loads(job["spec"])["source"],
    }


class Queue(Store):
    def __init__(self, root, clock=time.time):
        super().__init__(root)
        self.clock = clock

    def _event(
        self, batch, event, step=None, idx=None, node=None, fault=None, **detail
    ):
        self.db.execute(
            "INSERT INTO history(batch,step,idx,event,node,at,fault,detail) VALUES (?,?,?,?,?,?,?,?)",
            (batch, step, idx, event, node, self.clock(), fault, json.dumps(detail)),
        )

    def _job(self, batch):
        row = self.db.execute(
            "SELECT * FROM batches WHERE id=?", (name(batch),)
        ).fetchone()
        need(row is not None, "找不到批次")
        return row

    def _check(self, job, action):
        now = int(self.clock())
        result = review(
            {
                "project": self.uid,
                "batch": job["id"],
                "revision": job["revision"],
                "material": identity(job)["source"][:40],
                "prefs": job["prefs"],
                "action": action,
                "revoked": bool(job["revoked"]),
                "clocks": json.loads(job["clocks"]),
                "now": now,
                "commit": now,
            }
        )
        if result["issues"]:
            raise PermissionError("、".join(result["issues"]))
        # Renewing an unrelated URL must not invalidate a running local worker.
        keys = {
            "send": ("object", "input_url", "retention"),
            "fetch": ("output_url", "retention"),
            "reuse": ("object", "retention"),
            "read": ("retention",),
        }[action]
        clocks = json.loads(job["clocks"])
        return digest(
            [
                self.uid,
                job["id"],
                job["spec"],
                identity(job),
                action,
                [clocks[k] for k in keys],
            ]
        )

    def submit(
        self,
        source,
        *,
        series,
        approved=False,
        revision=1,
        prefs="default",
        lane="production",
        local=None,
        zone="UTC",
        fold=0,
        days=1,
        after=(),
        ttl=86400,
        expires=None,
        supersedes=None,
        **options,
    ):
        need(approved is True, "需显式授权本地执行")
        name(series)
        name(prefs)
        number(revision, 1)
        number(ttl, 1, 365 * 86400)
        need(lane in ("diagnostic", "production"), "未知通道")
        need(len(after) <= 16 and len(set(after)) == len(after), "依赖重复或过多")
        due = slots(local, zone, fold, days)
        kind, spec = media.prepare(self, source, **options)
        payload = json.dumps(spec, sort_keys=True)
        ids = []
        overrides = expires or {}
        need(set(overrides) <= set(CLOCKS), "未登记的期限类型")
        now = int(self.clock())
        clocks = json.dumps(
            {k: now + number(overrides.get(k, ttl), 1, 365 * 86400) for k in CLOCKS}
        )
        need(not supersedes or days == 1, "单批改稿不可同时生成多日计划")
        with atomic(self.db):
            if supersedes:
                old = self._job(supersedes)
                need(
                    revision > old["revision"]
                    and old["state"] not in ("cancelled", "revoked"),
                    "更新必须对应有效的旧修订",
                )
                self._revoke(supersedes)
            for parent in after:
                need(
                    self._job(parent)["state"] not in ("cancelled", "revoked"),
                    "前置已终止",
                )
            for stamp in due:
                batch = sha256(json.dumps([series, stamp]).encode()).hexdigest()[:32]
                ids.append(batch)
                existing = self.db.execute(
                    "SELECT * FROM batches WHERE id=?", (batch,)
                ).fetchone()
                if existing:
                    need(not supersedes, "改稿必须使用新系列")
                    deps = self._parents(batch)
                    need(
                        (
                            existing["spec"],
                            existing["revision"],
                            existing["prefs"],
                            existing["lane"],
                            existing["zone"],
                            set(deps),
                        )
                        == (payload, revision, prefs, lane, zone, set(after)),
                        "周期标识冲突，请使用新系列或另建修订",
                    )
                    continue
                self.db.execute(
                    "INSERT INTO batches(id,series,due,zone,lane,kind,spec,state,clocks,revision,prefs) VALUES(?,?,?,?,?,?,?,'queued',?,?,?)",
                    (
                        batch,
                        series,
                        stamp,
                        zone,
                        lane,
                        kind,
                        payload,
                        clocks,
                        revision,
                        prefs,
                    ),
                )
                self.db.executemany(
                    "INSERT INTO deps VALUES(?,?)", ((batch, p) for p in after)
                )
                start = 1 if kind == "pages" else 0
                parts = [(batch, kind, i) for i in range(start, start + spec["count"])]
                if kind == "frame":
                    parts.append((batch, "encode", 0))
                self.db.executemany(
                    "INSERT INTO parts(batch,step,idx) VALUES(?,?,?)", parts
                )
                self._event(
                    batch,
                    "authorized",
                    due=stamp,
                    parts=len(parts),
                    supersedes=supersedes,
                )
        return ids

    def _parents(self, batch):
        return [
            r[0]
            for r in self.db.execute("SELECT parent FROM deps WHERE batch=?", (batch,))
        ]

    def _halt(self, batch, target, reason=None):
        self.db.execute("UPDATE batches SET state=? WHERE id=?", (target, batch))
        self.db.execute(
            "UPDATE parts SET state='pending',token=NULL,until=NULL WHERE batch=? AND state='running'",
            (batch,),
        )
        self._event(batch, target, fault=reason)

    def _revoke(self, batch):
        affected = self.db.execute(
            """WITH RECURSIVE descendants(id) AS (
            VALUES(?) UNION SELECT deps.batch FROM descendants JOIN deps ON deps.parent=descendants.id)
            SELECT id FROM descendants""",
            (batch,),
        ).fetchall()
        for (current,) in affected:
            self.db.execute("UPDATE batches SET revoked=1 WHERE id=?", (current,))
            self._halt(current, "revoked", "denied")

    def control(self, batch, op):
        with atomic(self.db):
            job = self._job(batch)
            if op == "revoke":
                self._revoke(batch)
                return
            legal = {
                "pause": ({"queued"}, "paused"),
                "resume": ({"paused", "error"}, "queued"),
                "cancel": ({"queued", "error", "paused"}, "cancelled"),
            }
            need(op in legal and job["state"] in legal[op][0], "非法状态转换")
            if op == "resume":
                self._check(job, "reuse")
            self._halt(batch, legal[op][1])

    def diagnostics(self, enabled):
        need(type(enabled) is bool, "诊断开关无效")
        with atomic(self.db):
            self.db.execute(
                "UPDATE settings SET value=? WHERE key='diagnostic'",
                ("enabled" if enabled else "paused",),
            )
            if not enabled:
                for job in self.db.execute(
                    "SELECT id FROM batches WHERE lane='diagnostic' AND state='queued'"
                ):
                    self.db.execute(
                        "UPDATE parts SET state='pending',token=NULL,until=NULL WHERE batch=? AND state='running'",
                        (job["id"],),
                    )
                    self._event(job["id"], "diagnostic_suspended")

    def renew(self, batch, key, seconds, *, revision, prefs, source):
        """Renew URL leases only. Object replacement or expired local retention requires a new revision."""
        need(key in ("input_url", "output_url"), "不能续签对象本身或本地保留期")
        number(seconds, 1, 365 * 86400)
        with atomic(self.db):
            job = self._job(batch)
            need(
                identity(job)
                == {"revision": revision, "prefs": prefs, "source": source},
                "修订、材料或偏好已经变化",
            )
            need(job["state"] != "cancelled", "已取消")
            self._check(job, "reuse" if key == "input_url" else "read")
            self.read("cache", source)
            clocks = json.loads(job["clocks"])
            clocks[key] = min(
                int(self.clock()) + seconds,
                clocks["retention"],
                clocks["object"] if key == "input_url" else clocks["retention"],
            )
            self.db.execute(
                "UPDATE batches SET clocks=? WHERE id=?", (json.dumps(clocks), batch)
            )
            self._event(batch, "renewed", clock=key, until=clocks[key])
            return clocks

    def _enabled(self):
        return (
            self.db.execute(
                "SELECT value FROM settings WHERE key='diagnostic'"
            ).fetchone()[0]
            == "enabled"
        )

    def _ready(self, job):
        if job["lane"] == "diagnostic" and not self._enabled():
            return False
        return all(
            self._job(parent)["state"] == "done" for parent in self._parents(job["id"])
        )

    def preflight(self, job):
        spec = json.loads(job["spec"])
        self.directory("models")
        size = self.directory("cache").joinpath(spec["source"]).stat().st_size
        reserve = size * 2
        if job["kind"] == "frame":
            if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
                raise FileNotFoundError("缺少本机编码组件")
            reserve = spec["width"] * spec["height"] * 4 + 32768
            count = self.db.execute(
                "SELECT count(*) FROM parts WHERE batch=? AND state!='done' AND step='frame'",
                (job["id"],),
            ).fetchone()[0]
            self.directory("cache", reserve * (count + spec["count"]))
            self.directory("output", reserve * spec["count"])
        else:
            self.directory("cache", reserve)
        return spec

    def claim(self, node, ttl=180, *, frame_batch=None):
        name(node)
        number(ttl, 1, 3600)
        with atomic(self.db):
            jobs = self.db.execute(
                "SELECT * FROM batches WHERE state='queued' AND due<=? ORDER BY due,rowid",
                (self.clock(),),
            ).fetchall()
            for job in jobs:
                batch = job["id"]
                if frame_batch and frame_batch != batch:
                    continue
                if not self._ready(job):
                    continue
                part = self.db.execute(
                    """SELECT * FROM parts WHERE batch=? AND (state='pending' OR (state='running' AND until<=?))
                    AND (step!='encode' OR NOT EXISTS (SELECT 1 FROM parts p WHERE p.batch=? AND p.step='frame' AND p.state!='done'))
                    ORDER BY idx LIMIT 1""",
                    (batch, self.clock(), batch),
                ).fetchone()
                if part is None or (frame_batch and part["step"] != "frame"):
                    continue
                try:
                    if frame_batch:
                        self._check(job, "send")
                    binding = self._check(job, "reuse")
                    spec = self.preflight(job)
                except (ValueError, OSError) as e:
                    self._halt(batch, "error", fault(e))
                    continue
                step, idx = part["step"], part["idx"]
                token = uuid4().hex
                if part["state"] == "running":
                    self._event(
                        batch, "expired", step, idx, part["node"], "interrupted"
                    )
                until = self.clock() + ttl
                self.db.execute(
                    "UPDATE parts SET state='running',token=?,node=?,until=?,tries=tries+1 WHERE batch=? AND step=? AND idx=?",
                    (token, node, until, batch, step, idx),
                )
                self._event(batch, "start", step, idx, node, attempt=part["tries"] + 1)
                return {
                    "batch": batch,
                    "step": step,
                    "idx": idx,
                    "node": node,
                    "token": token,
                    "until": until,
                    "spec": spec,
                    "binding": binding,
                }

    def _valid(self, lease):
        row = self.db.execute(
            """SELECT * FROM parts WHERE token=? AND batch=? AND step=? AND idx=? AND node=? AND state='running' AND until>?""",
            (
                lease["token"],
                lease["batch"],
                lease["step"],
                lease["idx"],
                lease["node"],
                self.clock(),
            ),
        ).fetchone()
        return row is not None

    def finish(self, lease, data, elapsed, detail, *, fetch_binding=None):
        batch, step, idx, node = map(lease.get, ("batch", "step", "idx", "node"))
        with atomic(self.db):
            if not self._valid(lease):
                return False
            job = self._job(batch)
            if not self._ready(job) or self._check(job, "reuse") != lease["binding"]:
                self._halt(batch, "error", "denied")
                return False
            if step == "frame":
                media.validate_frame(data, json.loads(job["spec"]))
            if fetch_binding:
                need(
                    self._check(self._job(batch), "fetch") == fetch_binding,
                    "回传授权变化",
                )
            area = "output" if step == "encode" else "cache"
            digest = self.write(area, data, EXT[step])
            if fetch_binding:
                need(
                    self._check(self._job(batch), "fetch") == fetch_binding,
                    "回传授权变化",
                )
            if not self._valid(lease) or self._check(job, "reuse") != lease["binding"]:
                raise PermissionError("回片时已过期")
            self.db.execute(
                "UPDATE parts SET state='done',token=NULL,until=NULL,content=?,size=?,elapsed=? WHERE token=?",
                (digest, len(data), elapsed, lease["token"]),
            )
            self._event(
                batch,
                "complete",
                step,
                idx,
                node,
                digest=digest,
                seconds=elapsed,
                **detail,
            )
            if not self.db.execute(
                "SELECT 1 FROM parts WHERE batch=? AND state!='done'", (batch,)
            ).fetchone():
                self._halt(batch, "done")
            return True

    def work(self, node, *, limit=0, ttl=180, timeout=120):
        number(limit, 0, 100000)
        number(timeout, 1, 3600)
        need(timeout < ttl, "超时必须短于租约")
        result = {
            "processed": 0,
            "completed": 0,
            "failed": 0,
            "stale": 0,
            "pid": os.getpid(),
        }
        while not limit or result["processed"] < limit:
            lease = self.claim(node, ttl)
            if not lease:
                break
            result["processed"] += 1
            start = time.perf_counter()
            try:
                data, detail = media.execute(self, lease, start + timeout)
                elapsed = time.perf_counter() - start
                if elapsed > timeout:
                    raise TimeoutError
                if self.finish(lease, data, elapsed, detail):
                    result["completed"] += 1
                else:
                    result["stale"] += 1
            except (
                ValueError,
                OSError,
                LookupError,
                subprocess.SubprocessError,
                PyPdfError,
                Image.DecompressionBombError,
            ) as exc:
                with atomic(self.db):
                    if self._valid(lease):
                        self._event(
                            lease["batch"],
                            "failure",
                            lease["step"],
                            lease["idx"],
                            node,
                            fault(exc),
                            seconds=time.perf_counter() - start,
                        )
                        self._halt(lease["batch"], "error", fault(exc))
                result["failed"] += 1
        result["held"] = self.db.execute(
            "SELECT count(*) FROM batches WHERE state='error'"
        ).fetchone()[0]
        return result

    def status(self, batch, trace=False):
        job = self._job(batch)
        blocked = [p for p in self._parents(batch) if self._job(p)["state"] != "done"]
        parts = [
            dict(row)
            for row in self.db.execute(
                "SELECT step,idx,state,tries,size,elapsed,content FROM parts WHERE batch=? ORDER BY rowid",
                (batch,),
            )
        ]
        events = []
        if trace:
            for row in self.db.execute(
                "SELECT * FROM history WHERE batch=? ORDER BY seq", (batch,)
            ):
                events.append(dict(row) | {"detail": json.loads(row["detail"])})
        spec = json.loads(job["spec"])
        expires = json.loads(job["clocks"])
        return dict(
            id=batch,
            kind=job["kind"],
            lane=job["lane"],
            due=job["due"],
            zone=job["zone"],
            state=job["state"],
            diagnostics=self._enabled(),
            inputs={
                k: v
                for k, v in spec.items()
                if k in ("width", "height", "fps", "count")
            },
            dependencies=self._parents(batch),
            elapsed_worker_seconds=sum(p["elapsed"] or 0 for p in parts),
            blocked_by=blocked,
            parts=parts,
            events=events,
            clocks=expires,
            retries=sum(max(0, part["tries"] - 1) for part in parts),
            **identity(job),
            expired=[k for k, v in expires.items() if v <= self.clock()],
            independent_acceptance=False,
        )

    def estimate(self, batch):
        job = self._job(batch)
        self._check(job, "reuse")
        need(job["kind"] == "frame", "仅适用于视频")
        spec = self.preflight(job)
        sample = media.estimate(self, spec)
        return sample | {
            "executor": "cpu",
            "gpu_used": False,
            "free_cache": shutil.disk_usage(self.directory("cache")).free,
            "free_output": shutil.disk_usage(self.directory("output")).free,
        }
