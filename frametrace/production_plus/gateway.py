"""The second tool catalogue shares project locks, quotas and archival storage."""

from __future__ import annotations

import re
from uuid import uuid4

from fastapi import HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool

from .. import production_lab as lab
from ..production_lab import core
from ..store import Stale
from . import execute, feature, media_keys, registry, revision
from .packages import bundle


def _preflight(db, pid, v, job, source, media):
    lab._install(db)
    refs = lab._scope(db, pid, v, writing=True)
    lab._rights(db, pid, refs | {source, *media})
    if job["parent"]:
        prior = lab._read(db, pid, v, job["parent"], refs)
        if (
            prior["result"]["step"] != job["step"]
            or prior["result"]["catalog"] != job["catalog"]
        ):
            raise Stale("只能派生本项目、同修订和同版工具的记录")
    return lab._lookup(db, pid, v, job, source, refs), refs


def run(store, pid, v, job):
    if type(job) is not dict or job.keys() != {
        "catalog",
        "step",
        "client_id",
        "parent",
        "inputs",
    }:
        raise ValueError("请提交完整运行参数")
    if not isinstance(job["client_id"], str) or not re.fullmatch(
        r"[a-z0-9-]{16,64}", job["client_id"]
    ):
        raise ValueError("请求编号无效")
    if job["catalog"] != revision():
        raise Stale("扩展目录已更新，请刷新并复核输入")
    parent = job["parent"]
    if parent is not None and not (
        type(parent) is str and re.fullmatch("[0-9a-f]{32}", parent)
    ):
        raise ValueError("上次记录编号无效")
    item = feature(job["step"])
    data = job["inputs"]
    source = core.validate(item, data)
    media = media_keys(data)
    with store.tx() as db:
        cached, _ = _preflight(db, pid, v, job, source, media)
        if cached:
            return cached
    if not lab.WORKERS.acquire(blocking=False):
        raise HTTPException(429, "本机任务已满，请稍后重试")
    try:
        report, files = execute(item, data)
        raw = core.encode(report, core.DATA_LIMIT + 256)
        params = core.encode(data, core.INPUT_LIMIT)
        size = len(raw) + len(params) + sum(len(b) for b in files.values())
        with store.tx() as db:
            cached, refs = _preflight(db, pid, v, job, source, media)
            if cached:
                return cached
            used = db.execute(
                "select coalesce(sum(bytes),0) from lab_runs where pid=?", (pid,)
            ).fetchone()[0]
            if used + size > 512 * core.MIB:
                raise ValueError("本项目制作记录超过 512 MiB，请使用新工程")
            uid = uuid4().hex
            origin = "example" if data == item.example else "edited"
            db.execute(
                """insert into lab_runs(pid,v,step,job,client_id,parent,profile,origin,
                        input_hash,input,report,report_hash,summary,bytes) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    pid,
                    v,
                    item.step,
                    uid,
                    job["client_id"],
                    parent,
                    job["catalog"],
                    origin,
                    source,
                    params,
                    raw,
                    core.sha(raw),
                    report["summary"][:250],
                    size,
                ),
            )
            db.executemany(
                "insert into lab_files(job,name,body) values(?,?,?)",
                [(uid, n, b) for n, b in files.items()],
            )
            lab.record_sources(db, pid, uid, media, source, report)
            return lab._read(db, pid, v, uid, refs)
    finally:
        lab.WORKERS.release()


def _internal(audience):
    if audience != "internal":
        raise HTTPException(403, "本机复演记录仅供内部核稿")


def attach(app, get_store):
    root = "/api/plus/{pid}/{v}"

    @app.get("/api/plus/catalog")
    def catalog():
        from .recipes import RECIPES, example

        return {
            "revision": revision(),
            "items": [f.describe() for f in registry().values()],
            "recipes": [example(k) for k in RECIPES],
        }

    @app.post(root + "/lesson")
    async def lesson(pid: str, v: int, req: Request, audience: str = "internal"):
        _internal(audience)
        buf = bytearray()
        async for chunk in req.stream():
            if len(buf) + len(chunk) > lab.LIMIT:
                raise HTTPException(413, "单次输入不能超过 2 MiB")
            buf.extend(chunk)
        return await run_in_threadpool(
            render_lesson, get_store(), pid, v, core.parse(bytes(buf), lab.LIMIT)
        )

    @app.post(root + "/run")
    async def submit(pid: str, v: int, req: Request, audience: str = "internal"):
        _internal(audience)
        buf = bytearray()
        async for chunk in req.stream():
            if len(buf) + len(chunk) > lab.LIMIT:
                raise HTTPException(413, "单次输入不能超过 2 MiB")
            buf.extend(chunk)
        return await run_in_threadpool(
            run, get_store(), pid, v, core.parse(bytes(buf), lab.LIMIT)
        )

    @app.get(root + "/history")
    def history(
        pid: str, v: int, step: int, before: int = 0, audience: str = "internal"
    ):
        _internal(audience)
        feature(step)
        if not 0 <= before < 2**63:
            raise ValueError("无效的分页位置")
        with get_store().tx() as db:
            lab._install(db)
            lab._rights(db, pid, lab._scope(db, pid, v))
            result = db.execute(
                """select id,job,parent,step,stamp,origin,bytes from lab_runs
              where pid=? and v=? and step=? and (?=0 or id<?) order by id desc limit 21""",
                (pid, v, step, before, before),
            ).fetchall()
            versions = db.execute(
                "select distinct v from lab_runs where pid=? and step=? order by v desc",
                (pid, step),
            ).fetchall()
            return {
                "items": [dict(r) for r in result[:20]],
                "next": result[19]["id"] if len(result) > 20 else None,
                "versions": [r[0] for r in versions],
            }

    @app.get(root + "/cases/{job}")
    def download(
        pid: str, v: int, job: str, result_sha256: str, audience: str = "internal"
    ):
        _internal(audience)
        store = get_store()
        with store.tx() as db:
            lab._install(db)
            record = lab._read(db, pid, v, job, lab._scope(db, pid, v))
            report = record["result"]
            if report["step"] > 400:
                raise ValueError("请通过制作工坊下载对应的复演包")
            if report["result_sha256"] != result_sha256:
                raise Stale("结果与当前预览不一致")
            files = dict(
                db.execute("select name,body from lab_files where job=?", (job,))
            )
        raw, pin = bundle(record["inputs"], report, files)
        # The file may be large enough for rights or archive state to change.
        with store.tx() as db:
            current = lab._read(db, pid, v, job, lab._scope(db, pid, v))
            if current["result"]["result_sha256"] != result_sha256:
                raise Stale("压包期间结果已变化，请重新预览")
        name = f"FT-{report['step']}-{job[:8]}.zip"
        return Response(
            raw,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "X-Manifest-SHA256": pin,
                "X-Content-SHA256": core.sha(raw),
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )


def render_lesson(store, pid, v, params):
    import io
    import zipfile
    from pathlib import Path
    from tempfile import TemporaryDirectory

    from .flow import run_flow
    from .recipes import make

    if type(params) is not dict or params.keys() != {
        "catalog",
        "recipe",
        "job",
        "result_sha256",
    }:
        raise ValueError("缺少讲解流程参数")
    if params["catalog"] != revision():
        raise Stale("讲解流程已更新，请刷新复核")
    if type(params["job"]) is not str or not re.fullmatch(
        "[0-9a-f]{32}", params["job"]
    ):
        raise ValueError("请指定已保存的本机记录")
    refs = set()

    def check_rights():
        with store.tx() as db:
            lab._install(db)
            record = lab._read(
                db, pid, v, params["job"], refs | lab._scope(db, pid, v, writing=True)
            )
            if (
                record["result"]["result_sha256"] != params["result_sha256"]
                or record["result"]["catalog"] != revision()
            ):
                raise Stale("原始结果与预览或当前工具不符")
            return record

    saved = check_rights()
    doc = make(params["recipe"], saved["inputs"])
    step = doc["nodes"][0]["step"]
    if step != saved["result"]["step"]:
        raise ValueError("请选择与输入来源相符的流程")
    if not lab.WORKERS.acquire(blocking=False):
        raise HTTPException(429, "请等待本机其他任务完成")
    try:

        def collect(n, data, report, files):
            refs.add(report["input_sha256"])
            refs.update(f["sha256"] for f in report["files"])
            refs.update(media_keys(data))

        with TemporaryDirectory(prefix="ft-lesson-") as tmp:
            directory = Path(tmp) / "lesson"
            record = run_flow(doc, directory, observe=collect)
            if record["nodes"][0]["result_sha256"] != params["result_sha256"]:
                raise Stale("复算结果与原始记录不一致，请检查版本及输入")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as archive:
                for file in sorted(directory.iterdir()):
                    archive.write(file, file.name)
            raw = buf.getvalue()
        check_rights()
        return Response(
            raw,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="FT-lesson-{step}.zip"',
                "X-Manifest-SHA256": record["index_sha256"],
                "X-Content-SHA256": core.sha(raw),
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )
    finally:
        lab.WORKERS.release()
