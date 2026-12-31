"""Local project routes sharing the existing lab quota, rights and immutable archive."""

from __future__ import annotations

import re
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from .. import production_lab as lab
from ..production_lab import core
from ..production_plus import media_keys
from ..production_plus.gateway import _internal, _preflight
from ..production_plus.packages import bundle
from ..store import Stale
from . import execute, feature, registry, revision
from .briefs import SCENES, recipes
from .packages import lesson


def _run(store, pid, v, params):
    if type(params) is not dict or params.keys() != {
        "step",
        "catalog",
        "client_id",
        "parent",
        "inputs",
    }:
        raise ValueError("请提交完整工坊参数")
    uid, parent = params["client_id"], params["parent"]
    if (
        type(uid) is not str
        or not re.fullmatch("[a-z0-9-]{16,64}", uid)
        or (
            parent is not None
            and (type(parent) is not str or not re.fullmatch("[a-f0-9]{32}", parent))
        )
    ):
        raise ValueError("请检查请求编号和来源记录")
    task = feature(params["step"])
    if params["catalog"] != revision():
        raise Stale("工坊目录已更新，请刷新后复核")
    data = params["inputs"]
    source = core.validate(task, data)
    media = media_keys(data)
    with store.tx() as db:
        hit, _ = _preflight(db, pid, v, params, source, media)
        if hit:
            return hit
    report, files = execute(task, data)
    inputs = core.encode(data, core.INPUT_LIMIT)
    raw = core.encode(report, core.DATA_LIMIT + 256)
    size = len(raw) + len(inputs) + sum(map(len, files.values()))
    with store.tx() as db:
        hit, refs = _preflight(db, pid, v, params, source, media)
        if hit:
            return hit
        total = db.execute(
            "select coalesce(sum(bytes),0) from lab_runs where pid=?", (pid,)
        ).fetchone()[0]
        if total + size > 512 * core.MIB:
            raise ValueError("制作记录超过 512 MiB，请分工程保存")
        job = uuid4().hex
        origin = "example" if data == task.example else "edited"
        db.execute(
            """insert into lab_runs(pid,v,step,job,client_id,parent,profile,origin,
            input_hash,input,report,report_hash,summary,bytes) values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                pid,
                v,
                task.step,
                job,
                uid,
                parent,
                params["catalog"],
                origin,
                source,
                inputs,
                raw,
                core.sha(raw),
                report["summary"][:250],
                size,
            ),
        )
        db.executemany(
            "insert into lab_files(job,name,body) values(?,?,?)",
            [(job, name, content) for name, content in files.items()],
        )
        lab.record_sources(db, pid, job, media, source, report)
        return lab._read(db, pid, v, job, refs)


def _limited(fn, *args):
    if not lab.WORKERS.acquire(blocking=False):
        raise HTTPException(429, "本机制作任务已满，请稍后再试")
    try:
        return fn(*args)
    finally:
        lab.WORKERS.release()


async def _request(req):
    buf = bytearray()
    async for chunk in req.stream():
        if len(buf) + len(chunk) > lab.LIMIT:
            raise HTTPException(413, "单次输入不能超过 2 MiB")
        buf.extend(chunk)
    return core.parse(bytes(buf), lab.LIMIT)


def _export(store, pid, v, job, digest, template=None):
    with store.tx() as db:
        lab._install(db)
        saved = lab._read(
            db, pid, v, job, lab._scope(db, pid, v, writing=template is not None)
        )
        result = saved["result"]
        task = feature(result["step"])
        if result["result_sha256"] != digest:
            raise Stale("预览结果已变化，停止下载")
        files = dict(db.execute("select name,body from lab_files where job=?", (job,)))
    raw, pin = bundle(saved["inputs"], result, files)
    if template is not None:
        if task.step not in SCENES or template != SCENES[task.step][0]:
            raise ValueError("请选择与这条记录匹配的讲解流程")
        if result["catalog"] != revision():
            raise Stale("工坊目录已变化，请在新版复算")
        fresh, outputs = execute(task, saved["inputs"])
        if result != fresh or outputs != files:
            raise Stale("源数据与复算结果不一致")
        raw, pin = lesson(raw, pin, result, files)
    with store.tx() as db:
        lab._read(db, pid, v, job, lab._scope(db, pid, v, writing=template is not None))
    return Response(
        raw,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="FT-{task.step}-{job[:8]}.zip"',
            "X-Manifest-SHA256": pin,
            "X-Content-SHA256": core.sha(raw),
            "Content-Security-Policy": "sandbox; default-src 'none'",
            "Cache-Control": "no-store",
        },
    )


def attach(app, get_store):
    root = "/api/workshop/{pid}/{v}"

    @app.get("/api/workshop/catalog")
    def catalog():
        return {
            "revision": revision(),
            "items": [f.describe() for f in registry().values()],
            "recipes": recipes(),
        }

    @app.post(root + "/run")
    async def compute(pid: str, v: int, req: Request, audience: str = "internal"):
        _internal(audience)
        return await run_in_threadpool(
            _limited, _run, get_store(), pid, v, await _request(req)
        )

    @app.get(root + "/history")
    def history(
        pid: str, v: int, step: int, before: int = 0, audience: str = "internal"
    ):
        _internal(audience)
        feature(step)
        if not 0 <= before < 2**63:
            raise ValueError("请检查分页位置")
        with get_store().tx() as db:
            lab._install(db)
            lab._rights(db, pid, lab._scope(db, pid, v))
            rows = db.execute(
                """select id,job,parent,step,stamp,origin,bytes from lab_runs
                where pid=? and v=? and step=? and (?=0 or id<?) order by id desc limit 21""",
                (pid, v, step, before, before),
            ).fetchall()
            versions = db.execute(
                "select distinct v from lab_runs where pid=? and step=? order by v desc",
                (pid, step),
            )
            return {
                "items": [dict(r) for r in rows[:20]],
                "versions": [r[0] for r in versions],
                "next": rows[19]["id"] if len(rows) > 20 else None,
            }

    @app.get(root + "/cases/{job}")
    def download(
        pid: str, v: int, job: str, result_sha256: str, audience: str = "internal"
    ):
        _internal(audience)
        return _limited(_export, get_store(), pid, v, job, result_sha256)

    @app.post(root + "/lesson")
    async def material(pid: str, v: int, req: Request, audience: str = "internal"):
        _internal(audience)
        data = await _request(req)
        if (
            type(data) is not dict
            or data.keys() != {"recipe", "job", "catalog", "result_sha256"}
            or any(type(k) is not str for k in data.values())
        ):
            raise ValueError("讲解流程字段不完整")
        if data["catalog"] != revision():
            raise Stale("请刷新工具修订")
        return await run_in_threadpool(
            _limited,
            _export,
            get_store(),
            pid,
            v,
            data["job"],
            data["result_sha256"],
            data["recipe"],
        )
