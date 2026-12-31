"""Production lab — local, revision-bound working records, never approval receipts."""

from __future__ import annotations

import re
import threading
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from .. import desk, egress8
from ..projects import Project
from ..store import Stale
from .core import (
    DATA_LIMIT,
    INPUT_LIMIT,
    MIB,
    encode,
    execute,
    feature,
    parse,
    registry,
    revision,
    sha,
    validate,
)
from .integrity import (
    MAX_DEPTH,
    backfill_media,
    checked_row,
    media_keys,
    record_sources,
)

LIMIT = INPUT_LIMIT + 2048
WORKERS = threading.BoundedSemaphore(2)


def _install(db):
    db.execute("""
        create table if not exists lab_runs(
          id integer primary key, pid text not null, v integer not null, step integer not null,
          job text unique not null, client_id text not null, parent text,
          profile text not null, origin text not null, input_hash text not null, input blob not null,
          report blob not null, report_hash text not null, summary text not null,
          bytes integer not null, stamp text not null default current_timestamp,
          unique(pid,v,client_id), foreign key(pid,v) references revision(pid,v),
          foreign key(parent) references lab_runs(job))""")
    db.execute(
        "create table if not exists art_sources(pid text, asset text, source text, batch text, primary key(pid,asset,source,batch))"
    )
    db.execute("create index if not exists art_batch on art_sources(pid,batch,asset)")
    db.execute("create index if not exists lab_recent on lab_runs(pid,v,step,id)")
    db.execute("""
        create table if not exists lab_files(
          job text not null references lab_runs(job) on delete cascade,
          name text not null, body blob not null, primary key(job,name))""")


def _scope(db, pid, v, *, writing=False):
    if not 0 < v < 2**63:
        raise ValueError("修订序号无效")
    if writing:
        desk.current(db, pid, v)
    if db.execute(
        "select 1 from desk_archive where pid=? and archived=1", (pid,)
    ).fetchone():
        raise Stale("工程已归档，请先恢复")
    raw = db.execute(
        "select body from revision where pid=? and v=?", (pid, v)
    ).fetchone()
    if not raw:
        raise KeyError()
    backfill_media(db, pid)
    return egress8.keys(Project.model_validate_json(raw[0]))


def _rights(db, pid, refs):
    if egress8.inspect(db, egress8.art_ancestry(db, pid, refs), []):
        raise Stale("工程或产物的原件许可受限，请核对授权与有效期")


def _read(db, pid, v, job, refs):
    # Read the entire lineage in the same DB transaction. The parent must
    # predate its child, belong to the same scope, and still be licensed.
    source = job
    record = None
    previous = 2**63
    evidence = set(refs)
    for _ in range(MAX_DEPTH):
        row = db.execute(
            "select * from lab_runs where job=? and pid=? and v=?", (source, pid, v)
        ).fetchone()
        if row is None and record is None:
            raise KeyError()
        if (
            row is None
            or row["id"] >= previous
            or (record and row["step"] != record["result"]["step"])
        ):
            raise Stale("派生记录的来源无效")
        inputs, report = checked_row(db, row)
        evidence.add(row["input_hash"])
        evidence.update(media_keys(row["step"], inputs))
        evidence.update(f["sha256"] for f in report["files"])
        if record is None:
            record = {
                "job": job,
                "parent": row["parent"],
                "stamp": row["stamp"],
                "pid": pid,
                "v": v,
                "origin": row["origin"],
                "inputs": inputs,
                "result": report,
            }
        previous, source = row["id"], row["parent"]
        if source is None:
            _rights(db, pid, evidence)
            return record
    raise Stale("派生超过 128 层，请核对原始输入并另起任务")


def _lookup(db, pid, v, request, source, refs):
    prior = db.execute(
        "select job from lab_runs where pid=? and v=? and client_id=?",
        (pid, v, request["client_id"]),
    ).fetchone()
    if prior:
        old = _read(db, pid, v, prior["job"], refs)
        if (
            source != old["result"]["input_sha256"]
            or old["result"]["step"] != request["step"]
            or old["parent"] != request["parent"]
            or old["result"]["catalog"] != request["catalog"]
        ):
            raise Stale("该请求编号已有其他内容，请作为新任务重新运行")
        return old
    return None


def run(store, pid, v, request):
    if not isinstance(request, dict) or set(request) != {
        "catalog",
        "client_id",
        "step",
        "inputs",
        "parent",
    }:
        raise ValueError("请求字段不完整")
    if not isinstance(request["client_id"], str) or not re.fullmatch(
        "[a-z0-9-]{16,64}", request["client_id"]
    ):
        raise ValueError("需要独立的请求编号")
    if request["catalog"] != revision():
        raise Stale("工具已更新，请刷新后复核参数")
    item = feature(request["step"])
    inputs = request["inputs"]
    source = validate(item, inputs)
    media = media_keys(item.step, inputs)
    parent = request["parent"]
    if parent is not None and (
        not isinstance(parent, str) or not re.fullmatch("[a-f0-9]{32}", parent)
    ):
        raise ValueError("上次记录编号无效")
    with store.tx() as db:
        _install(db)
        refs = _scope(db, pid, v, writing=True)
        _rights(db, pid, refs | {source, *media})
        if (
            parent is not None
            and _read(db, pid, v, parent, refs)["result"]["step"] != item.step
        ):
            raise Stale("只能从同一工具的记录派生")
        hit = _lookup(db, pid, v, request, source, refs)
        if hit:
            return hit
    if not WORKERS.acquire(blocking=False):
        raise HTTPException(429, "本机正在处理其他制作任务，请稍后重试")
    try:
        report, files = execute(item, inputs)
    finally:
        WORKERS.release()
    raw = encode(report, DATA_LIMIT + 256)
    incoming = encode(inputs, INPUT_LIMIT)
    size = len(raw) + len(incoming) + sum(map(len, files.values()))
    job = uuid4().hex
    origin = "example" if inputs == item.example else "edited"
    with store.tx() as db:
        refs = _scope(db, pid, v, writing=True)
        if parent is not None:
            _read(db, pid, v, parent, refs)
        hit = _lookup(db, pid, v, request, source, refs)
        if hit:
            return hit
        used = db.execute(
            "select coalesce(sum(bytes),0) from lab_runs where pid=?", (pid,)
        ).fetchone()[0]
        if used + size > 512 * MIB:
            raise ValueError("本工程制作记录已达 512 MiB 上限，请在新工程中继续")
        db.execute(
            """insert into lab_runs
            (pid,v,step,job,client_id,parent,profile,origin,input_hash,input,report,report_hash,summary,bytes)
            values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                pid,
                v,
                item.step,
                job,
                request["client_id"],
                parent,
                revision(),
                origin,
                source,
                incoming,
                raw,
                sha(raw),
                report["summary"][:250],
                size,
            ),
        )
        db.executemany(
            "insert into lab_files(job,name,body) values(?,?,?)",
            [(job, k, body) for k, body in files.items()],
        )
        if media or item.step == 221:
            record_sources(db, pid, job, media, source, report)
        return _read(db, pid, v, job, refs)


def attach(app, get_store):
    base = "/api/lab/{pid}/{v}"

    @app.get("/api/lab/catalog")
    def catalog():
        return {
            "revision": revision(),
            "items": [f.describe() for f in registry().values()],
        }

    @app.post(base + "/run")
    async def compute(pid: str, v: int, req: Request, audience: str = "internal"):
        if audience != "internal":
            raise HTTPException(403, "制作记录仅供本机核稿")
        data = bytearray()
        async for chunk in req.stream():
            if len(data) + len(chunk) > LIMIT:
                raise HTTPException(413, "输入超过 2 MiB，请分批处理")
            data.extend(chunk)
        return await run_in_threadpool(
            run, get_store(), pid, v, parse(bytes(data), LIMIT)
        )

    @app.get(base + "/history")
    def history(
        pid: str, v: int, step: int, before: int = 0, audience: str = "internal"
    ):
        if audience != "internal":
            raise HTTPException(403, "制作记录仅供本机核稿")
        feature(step)
        if not 0 <= before < 2**63:
            raise ValueError("历史页码无效")
        with get_store().tx() as db:
            _install(db)
            _rights(db, pid, _scope(db, pid, v))
            # Do not expose input or result contents until their current rights are checked.
            items = db.execute(
                """select id,job,parent,step,stamp,origin,bytes from lab_runs
                where pid=? and v=? and step=? and (?=0 or id<?) order by id desc limit 21""",
                (pid, v, step, before, before),
            ).fetchall()
            return {
                "items": [dict(r) for r in items[:20]],
                "versions": [
                    r[0]
                    for r in db.execute(
                        "select distinct v from lab_runs where pid=? and step=? order by v desc",
                        (pid, step),
                    )
                ],
                "next": items[19]["id"] if len(items) > 20 else None,
            }

    @app.get(base + "/runs/{job}")
    def record(pid: str, v: int, job: str, audience: str = "internal"):
        if audience != "internal":
            raise HTTPException(403, "制作记录仅供本机核稿")
        with get_store().tx() as db:
            _install(db)
            return _read(db, pid, v, job, _scope(db, pid, v))

    @app.get(base + "/runs/{job}/file/{filename}")
    def file(pid: str, v: int, job: str, filename: str, audience: str = "internal"):
        if audience != "internal":
            raise HTTPException(403, "制作实验室仅供本地核稿，请另走交付审核")
        with get_store().tx() as db:
            _install(db)
            item = _read(db, pid, v, job, _scope(db, pid, v))
            desc = next(
                (a for a in item["result"]["files"] if a["name"] == filename), None
            )
            if not desc:
                raise KeyError()
            row = db.execute(
                "select body from lab_files where job=? and name=?", (job, filename)
            ).fetchone()
            if not row or sha(row[0]) != desc["sha256"]:
                raise Stale("文件缺失或被替换，请重新生成")
            return Response(
                row[0],
                media_type="application/octet-stream",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                    "Content-Security-Policy": "sandbox; default-src 'none'",
                },
            )
