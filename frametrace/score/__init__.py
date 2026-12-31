"""Project-scoped local previews. Generation is separate from read-only review."""

import json
from hashlib import sha256
from threading import BoundedSemaphore
from time import monotonic

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from .. import egress8, film_next, review_lab
from ..advisor.datafilm import check, checksum
from ..director import require_current
from ..film_next.tracks import DIALOGUE_LIMIT
from ..pipeline_registry import Registry
from ..pipeline_registry.catalog import ACE
from ..pipeline_registry.guard import clean, digest
from ..pipeline_registry.policy import restrictions
from ..power_review.common import binary
from ..store import Stale
from . import runtime
from .jobs import Jobs
from .mix import inspect_music, mix
from .weights import REVISION

slot = BoundedSemaphore(1)


def _schema(db):
    # Keep private previews outside the project's packaging tree. No prompt text,
    # deployment path or voice audio enters the receipt.
    db.execute("""CREATE TABLE IF NOT EXISTS score_tracks(
      pid TEXT, v INTEGER, request_id TEXT, sha TEXT, receipt TEXT NOT NULL,
      wav BLOB NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP,
      PRIMARY KEY(pid,v,request_id), UNIQUE(pid,v,sha),
      FOREIGN KEY(pid,v) REFERENCES revision(pid,v))""")
    db.execute("""CREATE TABLE IF NOT EXISTS score_events(
      pid TEXT, v INTEGER, request_id TEXT, action TEXT, status TEXT,
      elapsed_ms INTEGER, evidence TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP)""")


def _current(store, pid, v, hashes=(), *, expected=None, required=True):
    require_current(store, pid, v)
    _, project = store.read(pid, v)
    with store.tx() as db:
        from ..studio_ops.v102 import prepare

        prepare(db)
        registered = {r[0] for r in db.execute("SELECT DISTINCT sha FROM rights_log")}
        check(
            not egress8.inspect(
                db, (set(hashes) | egress8.keys(project)) & registered, []
            ),
            "关联音轨或项目素材已过期或撤回",
        )
    view = Registry(store.root).view(pid)
    step = next(item for item in view["steps"] if item["id"] == "music")
    selected = (
        step["status"] == "planned"
        and step["selected"] == [ACE]
        and any(
            x["id"] == ACE
            and x["source"] == "builtin"
            and x["protocol"] == "binary"
            and x["enabled"]
            for x in step["choices"]
        )
    )
    if expected and expected != view["fingerprint"]:
        raise Stale("配乐管线已变化，请刷新后复核")
    check(
        selected or not required,
        step["reason"] or "请先在管线中明确选择 ACE Music v1 Flash BF16",
    )
    return selected, view["fingerprint"]


def status(store, pid, v):
    selected, _ = _current(store, pid, v, required=False)
    tracks = []
    if selected:
        with store.tx() as db:
            _schema(db)
            for row in db.execute(
                "SELECT receipt,sha FROM score_tracks WHERE pid=? AND v=? ORDER BY rowid DESC",
                (pid, v),
            ):
                if not egress8.inspect(db, {row["sha"]}, []):
                    tracks.append(json.loads(row["receipt"]))
    reason = ""
    version = None
    try:
        version = runtime.installation().version
    except ValueError as exc:
        reason = str(exc)
    return {
        "ready": bool(version),
        "reason": reason,
        "selected": selected,
        "tracks": tracks,
        "model": ACE,
        "version": version,
        "precision": "BF16",
        "backend": "mlx",
        "staged": True,
        "weights_verified": False,
        "submission": False,
        "independent_acceptance": False,
    }


def _read(store, pid, v, source):
    checksum(source)
    with store.tx() as db:
        _schema(db)
        row = db.execute(
            "SELECT wav,receipt FROM score_tracks WHERE pid=? AND v=? AND sha=?",
            (pid, v, source),
        ).fetchone()
    check(row, "本版没有该配乐候选")
    meta = json.loads(row["receipt"])
    check(
        meta["sha256"] == sha256(row["wav"]).hexdigest() == source
        and meta["model"] == ACE,
        "配乐回片或版本摘要不符",
    )
    return row["wav"], meta


def _event(db, pid, v, key, action, state, start, details):
    db.execute(
        "INSERT INTO score_events(pid,v,request_id,action,status,elapsed_ms,evidence) VALUES(?,?,?,?,?,?,?)",
        (
            pid,
            v,
            key,
            action,
            state,
            round((monotonic() - start) * 1000),
            json.dumps(details),
        ),
    )


def _prepare(store, pid, v, data, expected=None):
    job = runtime.validate(data)
    clean(job, 8192)
    check("no_music" not in restrictions(job["prompt"]), "指令已禁止配乐")
    _, fp = _current(store, pid, v, expected=expected)
    return job, fp, runtime.installation()


def generate(store, pid, v, data, expected=None):
    job, fp, install = _prepare(store, pid, v, data, expected)
    key = digest([ACE, REVISION, install.version, job])
    start = monotonic()
    with store.tx() as db:
        _schema(db)
        prior = db.execute(
            "SELECT sha FROM score_tracks WHERE pid=? AND v=? AND request_id=?",
            (pid, v, key),
        ).fetchone()
        if not prior:
            _event(db, pid, v, key, "generate", "start", start, {})
    if prior:
        _, meta = _read(store, pid, v, prior["sha"])
        _current(store, pid, v, [prior["sha"]], expected=fp)
        with store.tx() as db:
            _event(
                db, pid, v, key, "generate", "reuse", start, {"sha256": prior["sha"]}
            )
        return {**meta, "reused": True}
    try:
        audio = runtime.render(
            job, install, lambda: _current(store, pid, v, expected=fp)
        )
        measurement = inspect_music(audio, job["seconds"])
        sha = measurement["sha256"]
        _current(store, pid, v, [sha], expected=fp)
        receipt = {
            **measurement,
            "model": ACE,
            "version": install.version,
            "backend": "mlx",
            "staged": True,
            "precision": "BF16",
            "weight_revision": REVISION,
            "weights_verified": True,
            "seed": job["seed"],
            "bpm": job["bpm"],
            "tempo_source": "requested",
            "request_id": key,
            "duration_ms": round((monotonic() - start) * 1000),
            "reused": False,
            "granted": False,
            "submission": False,
            "independent_acceptance": False,
        }
        with store.tx() as db:
            check(
                not db.execute(
                    "SELECT 1 FROM score_tracks WHERE pid=? AND v=? AND sha=?",
                    (pid, v, sha),
                ).fetchone(),
                "已有相同回片，请复核原候选",
            )
            db.execute(
                "INSERT INTO score_tracks(pid,v,request_id,sha,receipt,wav) VALUES (?,?,?,?,?,?)",
                (pid, v, key, sha, json.dumps(receipt), audio),
            )
            _event(db, pid, v, key, "generate", "preview", start, {"sha256": sha})
        return receipt
    except ValueError as exc:
        with store.tx() as db:
            _event(
                db,
                pid,
                v,
                key,
                "generate",
                "failed",
                start,
                {"type": type(exc).__name__},
            )
        raise


def _wav(audio, meta, name):
    return Response(
        audio,
        media_type="audio/wav",
        headers={
            "Content-Disposition": f'inline; filename="{name}.wav"',
            "X-Score-LUFS": str(meta["lufs"]),
            "X-Score-DBTP": str(meta["dbtp"]),
            "X-Score-SHA256": meta["sha256"],
            "X-Score-PCM-SHA256": meta["pcm_sha256"],
            "X-Score-Status": "preview-only",
        },
    )


def preview(store, pid, v, data, attachments):
    start = monotonic()
    _, fp = _current(store, pid, v)
    result = film_next.run(60, data)
    plan = result["plan"]
    check(
        not result["issues"] and plan["music"] and plan["music"]["origin"] == "local",
        "需要完整规格及与配乐摘要一致的成片和音乐授权",
    )
    check(
        result["dialogue_check"] and result["dialogue_check"]["sample_rate"] <= 48000,
        "请载入 8–48 kHz 单声道 PCM16 原对白",
    )
    check(not data["music"]["grant"]["stems"], "本次仅生成单条配乐，不能确认分轨授权")
    source = plan["music"]["source"]
    hashes = {plan["dialogue"], source} | attachments
    _current(store, pid, v, hashes, expected=fp)
    audio, meta = _read(store, pid, v, source)
    check(
        data["music"]["bpm"] == meta["bpm"] and meta["seconds"] * 24 == plan["frames"],
        "候选节拍或时长与本次计划不一致",
    )
    voice = binary(data["dialogue"]["wav"], DIALOGUE_LIMIT)
    mixed, info = mix(voice, audio, plan)
    _current(store, pid, v, hashes | {info["sha256"]}, expected=fp)
    with store.tx() as db:
        _event(
            db,
            pid,
            v,
            meta["request_id"],
            "mix",
            "preview",
            start,
            {**info, "plan_sha256": digest(plan)},
        )
    response = _wav(mixed, info, "dialogue-mix")
    # Keep this bounded independently of the number of cuts and dialogue windows.
    response.headers["X-Score-Receipt"] = json.dumps(
        {
            "schema": "frametrace.score.preview/1",
            "model": meta["model"],
            "weight_revision": meta["weight_revision"],
            "request_id": meta["request_id"],
            "seconds": meta["seconds"],
            "music_sha256": source,
            "music_pcm_sha256": meta["pcm_sha256"],
            "dialogue_sha256": info["dialogue_sha256"],
            "mix_sha256": info["sha256"],
            "mix_pcm_sha256": info["pcm_sha256"],
            "plan_sha256": digest(plan),
            "independent_acceptance": False,
        },
        separators=(",", ":"),
    )
    return response


async def _post(request, operation, store, pid, v, limit, jobs=None):
    check(
        request.headers.get("content-type", "").split(";")[0].strip().lower()
        == "application/json",
        "仅支持 JSON 输入",
    )
    if not slot.acquire(blocking=False):
        return JSONResponse(
            {"detail": "本机配乐任务运行中，请稍后刷新"}, status_code=429
        )
    transferred = False
    try:
        raw = bytearray()
        async for chunk in request.stream():
            check(len(raw) + len(chunk) <= limit, "配乐输入过大，请分段")
            raw.extend(chunk)
        data, hashes = review_lab.parse(raw)
        if operation is preview:
            return await run_in_threadpool(preview, store, pid, v, data, hashes)
        if jobs is not None:
            _, fp, _ = await run_in_threadpool(_prepare, store, pid, v, data)
            task = jobs.start(
                pid, v, lambda: generate(store, pid, v, data, expected=fp), slot
            )
            transferred = True
            return JSONResponse(task, status_code=202)
        return await run_in_threadpool(operation, store, pid, v, data)
    finally:
        if not transferred:
            slot.release()


def attach(app, get_store):
    path = "/api/score/{pid}/{v}"
    jobs = Jobs()

    @app.get(path)
    def listing(pid: str, v: int):
        catalog = status(get_store(), pid, v)
        return {
            **catalog,
            "active_job": jobs.active(pid, v) if catalog["selected"] else None,
        }

    @app.get(path + "/jobs/{ident}")
    def progress(pid: str, v: int, ident: str):
        store = get_store()
        item = jobs.read(pid, v, ident)
        hashes = [item["track"]["sha256"]] if item["state"] == "complete" else []
        _current(store, pid, v, hashes)
        return item

    @app.post(path + "/generate")
    async def create(request: Request, pid: str, v: int, background: bool = False):
        return await _post(
            request, generate, get_store(), pid, v, 8192, jobs if background else None
        )

    @app.get(path + "/track/{source}")
    def track(pid: str, v: int, source: str):
        store = get_store()
        checksum(source)
        _, fp = _current(store, pid, v, [source])
        audio, meta = _read(store, pid, v, source)
        _current(store, pid, v, [source], expected=fp)
        return _wav(audio, meta, "ace-music")

    @app.post(path + "/mix")
    async def combine(request: Request, pid: str, v: int):
        return await _post(request, preview, get_store(), pid, v, review_lab.LIMIT)
