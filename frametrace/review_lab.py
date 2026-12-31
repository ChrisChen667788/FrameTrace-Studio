"""Read-only local workbench. Project state is checked on both sides of each calculation."""

import json
import math
import re
from hashlib import sha256
from threading import BoundedSemaphore

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import egress8
from .production import need
from .store import Stale

LIMIT = 32 * 1024**2
slots = BoundedSemaphore(2)


def group(number, historical=False):
    if historical:
        if number in (14, 31, 35, 57, 58, 59, 60, 61, 62, 66, 70, 72, 82, 93, 99):
            from . import drawing_checks as module
        elif number in (
            22,
            23,
            133,
            134,
            136,
            153,
            154,
            155,
            156,
            157,
            158,
            159,
            160,
            182,
        ):
            from . import custody_checks as module
        elif number in (113, 115, 116, 117, 118, 119, 120, 129, 135, 174):
            from . import voice_checks as module
        elif number == 121:
            from . import rebuild_checks as module
        else:
            raise ValueError("该历史工单没有专项演练入口")
        return module
    need(type(number) is int and 19 <= number <= 100, "工序不在本次范围内")
    if number <= 26:
        from . import industrial_review as module
    elif number <= 30:
        from . import asset_review as module
    elif number <= 40:
        from . import power_review as module
    elif number <= 50:
        from . import bank_review as module
    elif number <= 60:
        from . import film_next as module
    elif number <= 70:
        from . import media_next as module
    elif number <= 80:
        from . import runtime_next as module
    elif number <= 90:
        from . import decision_next as module
    elif number == 93:
        from . import library_next as module
    elif number <= 96:
        from . import desk_next as module
    else:
        from . import delivery_next as module
    return module


def _unique(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "同一对象内存在重复字段")
    return d


def parse(raw):
    need(len(raw) <= LIMIT, "输入超过 32 MiB，请分段检查")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (json.JSONDecodeError, UnicodeError, RecursionError) as exc:
        raise ValueError("请导入 UTF-8 JSON 对象，检查引号、括号和嵌套层级") from exc
    need(type(data) is dict, "输入须为对象")
    hashes = {sha256(raw).hexdigest()}

    def verify(x, depth):
        need(depth <= 48, "嵌套过深")
        if type(x) is dict:
            for k, v in x.items():
                verify(k, depth + 1)
                verify(v, depth + 1)
        elif type(x) is list:
            for v in x:
                verify(v, depth + 1)
        elif type(x) is float:
            need(math.isfinite(x), "不接受非有限数值")
        elif type(x) is str:
            need(not re.search("[\ud800-\udfff]", x), "文本存在不完整字符")
            if len(x) == 64 and re.fullmatch("[0-9a-fA-F]{64}", x):
                hashes.add(x.lower())

    verify(data, 0)
    return data, hashes


def compute(store, pid, v, n, raw, historical=False):
    module = group(n, historical)
    data, hashes = parse(raw)

    def check():
        version, project = store.read(pid)
        if version != v:
            raise Stale("工程已变更。请保存输入并重新打开当前修订")
        with store.tx() as db:
            need(
                not db.execute(
                    "select 1 from desk_archive where pid=? and archived=1", (pid,)
                ).fetchone(),
                "工程已归档",
            )
            from .studio_ops.v102 import prepare

            prepare(db)
            # Avoid rescanning the rights log once per item for large manifests.
            db.execute("create index if not exists rights_by_sha on rights_log(sha,id)")
            registered = {
                r[0] for r in db.execute("select distinct sha from rights_log")
            }
            need(
                not egress8.inspect(
                    db, (hashes | egress8.keys(project)) & registered, []
                ),
                "关联素材授权已撤回或过期",
            )

    check()
    try:
        result = module.run(n, data)
    except (
        KeyError,
        TypeError,
        IndexError,
        ArithmeticError,
        AttributeError,
        RecursionError,
        UnicodeError,
    ) as exc:
        raise ValueError(
            "无法核对字段，请参照本项示例检查数据类型、长度与范围"
        ) from exc
    check()
    if not historical and n == 95 and "media_binding" in data:
        with store.tx() as db:
            build = db.execute(
                "select report from build where pid=? and v=? and status='ready' and error is null",
                (pid, v),
            ).fetchone()
        binding = result["media_binding"]
        try:
            original = json.loads(build[0]) if build and build[0] else None
        except (TypeError, ValueError):
            original = None
        need(
            isinstance(original, dict)
            and original.get("sha256") == binding["sha256"]
            and type(original.get("frames")) is int
            and original["frames"] == binding["frames"]
            and type(original.get("fps")) is int
            and original["fps"] * data["fps_den"] == data["fps_num"],
            "这份标注的母带、帧数或时基与本版成片不符，请切换到原工程修订",
        )
    response = JSONResponse(
        {
            "pid": pid,
            "v": v,
            "number": n,
            "historical": historical,
            "input_sha256": sha256(raw).hexdigest(),
            "result": result,
            "independent_acceptance": False,
            "submission": False,
        }
    )
    need(len(response.body) <= 40 * 1024**2, "报告超过 40 MiB，请缩小输入范围")
    return response


def attach(app, get_store):
    from . import library_next

    library_next.attach(app, get_store)

    @app.get("/api/review/example/{n}")
    def example(n: int, historical: bool = False):
        return group(n, historical).examples()[n]

    @app.post("/api/review/{pid}/{v}/68/master")
    def inspect_master(pid: str, v: int, body: dict):
        from .media_next.workspace_review import review_master

        if not slots.acquire(blocking=False):
            return JSONResponse(
                {"detail": "本机已有两项核对，请稍后重试"}, status_code=429
            )
        try:
            return review_master(get_store(), pid, v, body)
        finally:
            slots.release()

    @app.post("/api/review/{pid}/{v}/{n}")
    async def calculate(
        req: Request, pid: str, v: int, n: int, historical: bool = False
    ):
        need(
            req.headers.get("content-type", "").partition(";")[0].strip().lower()
            == "application/json",
            "仅支持 JSON 输入",
        )
        if not slots.acquire(blocking=False):
            return JSONResponse(
                {"detail": "本机已有两项核对，请稍后重试"}, status_code=429
            )
        try:
            raw = bytearray()
            async for chunk in req.stream():
                need(len(chunk) + len(raw) <= LIMIT, "单次输入上限 32 MiB")
                raw.extend(chunk)
            return await run_in_threadpool(
                compute, get_store(), pid, v, n, raw, historical
            )
        finally:
            slots.release()
