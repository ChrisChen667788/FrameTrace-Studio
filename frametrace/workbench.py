"""One revision-bound execution path for built-in production tools."""

import contextlib, json, math, re, shutil, os, threading, logging
from importlib import import_module
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from fastapi import Request
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from .store import Stale
from .package import digest
from . import studio_ops
from .version import VERSION


def schema(db):
    db.execute("""create table if not exists studio_run(
       seq integer primary key, pid text not null,v integer not null, op text not null,
       rid text unique not null, saved text default current_timestamp, inputs text not null,
       result text not null, files text not null, version text not null,
       foreign key(pid,v) references revision(pid,v))""")
    db.execute("create index if not exists studio_lookup on studio_run(pid,v,op,seq)")


def compact(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def valid(value, message):
    if not value:
        raise ValueError(message)


def verify_json(x, level=0):
    valid(level < 35, "数据层级过多")
    if isinstance(x, float):
        valid(math.isfinite(x), "数值不是有限数")
    if isinstance(x, str):
        valid("\x00" not in x, "包含不可见空字符")
    if isinstance(x, dict):
        for k, v in x.items():
            verify_json(k, level + 1)
            verify_json(v, level + 1)
    if isinstance(x, list):
        for v in x:
            verify_json(v, level + 1)


def read_payload(module, values, files):
    valid(
        isinstance(values, dict) and len(compact(values)) <= 1500000,
        "参数过大或类型不符",
    )
    verify_json(values)
    spec = module.SPEC
    fields = {f["key"]: f for f in spec["fields"]}
    valid(not ((set(values) | set(files)) - set(fields)), "包含未声明参数")
    d = {}
    saved = {}
    for k, f in fields.items():
        t = f["type"]
        x = values.get(k, f.get("default"))
        err = "请核对参数 · " + f["label"]
        if t == "file":
            valid(k not in values, "文件须从本机选择")
            filename, body = files.get(k, ("", None))
            valid(not f.get("required") or body, err)
            d[k] = body
            d[k + "_name"] = filename
            if body is not None:
                saved[k] = {
                    "name": filename,
                    "sha256": sha256(body).hexdigest(),
                    "size": len(body),
                }
            continue
        valid(k not in files, err)
        if t == "number":
            valid(
                type(x) in (float, int)
                and math.isfinite(x)
                and f.get("min", -1e15) <= x <= f.get("max", 1e15),
                err,
            )
            if f.get("step") == 1:
                valid(x == int(x), err)
                x = int(x)
        elif t == "select":
            valid(x in f["options"], err)
        elif t == "bool":
            valid(isinstance(x, bool), err)
        elif t in ("text", "textarea"):
            valid(isinstance(x, str) and len(x) <= 400000, err)
        elif t != "json":
            raise ValueError(err)
        d[k] = x
        saved[k] = x
    return d, compact(saved)


def unpack(row):
    r = dict(row)
    for name in ("inputs", "result", "files"):
        r[name] = json.loads(r[name])
    return r


class Context:
    def __init__(self, store, pid, v, out):
        self.store, self.pid, self.v, self.out = store, pid, v, out
        from .projects import Project

        view = store.view(pid)
        self.project = Project.model_validate(view["data"])
        if view["v"] != v:
            raise Stale("工程已更新。请重新打开后确认修订。")
        self.root = store.root / pid / str(v)
        self.dependencies = {}
        self.report = view["report"]
        with store.tx() as db:
            schema(db)

    def last(self, key):
        with self.store.tx() as db:
            row = db.execute(
                "select * from studio_run where pid=? and v=? and op=? order by seq desc limit 1",
                (self.pid, self.v, key),
            ).fetchone()
        if row:
            data = unpack(row)
            if key not in {"v102", "n009", "n010", "n011", "n012"}:
                from .egress8 import check_run

                check_run(self.store, data)
            self.dependencies[data["rid"]] = data
            return data
        return None

    def latest(self, key):
        row = self.last(key)
        return row["result"] if row else None

    def file(self, key, name):
        r = self.last(key)
        if not r:
            raise ValueError("请先完成前置工作 · " + key)
        return checked(self.store, r, name)


def checked(store, r, name, *, outgoing=False):
    m = next((f for f in r["files"] if f["name"] == name), None)
    if not m or Path(name).name != name:
        raise ValueError("未找到指定作品")
    root = store.root / r["pid"] / "studio" / r["rid"]
    p = root / name
    valid(
        p.is_file()
        and not p.is_symlink()
        and p.resolve().is_relative_to(store.root)
        and digest(p) == m["sha256"],
        "文件缺失或摘要不一致",
    )
    from .egress8 import check_run

    if not outgoing:
        check_run(store, r)
    if r["op"] in ("v403", "v404"):
        from datetime import date

        data = r["result"].get("data", {})
        if r["op"] == "v403" or data.get("mode") != "恢复原音":
            valid(
                data.get("until") and date.fromisoformat(data["until"]) >= date.today(),
                "录音许可缺失或已到期",
            )
            if r["op"] == "v404":
                valid(data.get("take"), "缺少原始录音指纹")
    if r["op"] == "v117":
        from .studio_ops.v117 import allow_download

        allow_download(store, r)
    return p


def execute(store, pid, v, op, values, files, ops):
    module = ops[op]
    with TemporaryDirectory(dir=store.root) as tmp:
        folder = Path(tmp) / "work"
        folder.mkdir()
        ctx = Context(store, pid, v, folder)
        valid(
            module.SPEC["kind"] in ("all", ctx.project.kind), "该工具不适用当前工程类型"
        )
        d, saved = read_payload(module, values, files)
        if op in {"n001", "n002", "n003", "x602"}:
            saved = compact(dict(fingerprint=sha256(saved.encode()).hexdigest()))
        try:
            result = module.run(ctx, d)
            valid(isinstance(result.get("summary"), str), "结果缺少摘要")
            raw = compact(result)
            valid(len(raw) < 12000000, "结果过大，请缩小输入范围")
        except ValueError:
            raise
        except (
            TypeError,
            KeyError,
            IndexError,
            ArithmeticError,
            AttributeError,
            RuntimeError,
            AssertionError,
        ) as exc:
            raise ValueError(
                "参数结构、取值或依赖不符合当前工具约束，请检查字段和前置成果"
            ) from exc
        except Exception as exc:
            logging.exception("Tool %s failed", op)
            raise ValueError("处理未完成，请核对素材编码及本地工具是否可用") from exc
        manifest = []
        for p in sorted(folder.iterdir()):
            valid(not p.is_symlink(), "不接收符号链接成果")
            if p.is_file():
                valid(not any(ch in p.name for ch in "\\\r\n"), "文件名不合法")
                manifest.append(
                    dict(name=p.name, sha256=digest(p), size=p.stat().st_size)
                )
            elif p.is_dir():
                shutil.rmtree(p)
        rid = uuid4().hex
        dest = store.root / pid / "studio" / rid
        dest.parent.mkdir(exist_ok=True, parents=True)
        try:
            with store.tx() as db:
                if op == "x602":
                    from .advisor.runner import before_save

                    prior = before_save(db, ctx, result)
                    if prior:
                        return prior
                db.execute(
                    "insert into studio_run(pid,v,op,rid,inputs,result,files,version) values(?,?,?,?,?,?,?,?)",
                    (pid, v, op, rid, saved, raw, compact(manifest), VERSION),
                )
                row = unpack(
                    db.execute(
                        "select * from studio_run where rid=?", (rid,)
                    ).fetchone()
                )
                from .egress8 import bind
                from .desk import current

                current(db, pid, v)
                bind(db, ctx, row)
                folder.rename(dest)
        except Exception:
            if dest.is_dir():
                shutil.rmtree(dest)
            raise
        return row


MILESTONES = ["5.19.2", "5.19.3", "5.19.4"] + [
    f"{major}.{i}.0" for major, count in [(6, 8), (7, 8), (8, 6)] for i in range(count)
]


def introduced(key):
    if key.startswith("x"):
        return VERSION
    if key.startswith("v"):
        return f"{key[1]}.{int(key[2:])}.0"
    group, step = divmod(int(key[1:]) - 1, 4)
    return MILESTONES[group] + ("-alpha.1", "-beta.1", "-rc.1", "")[step]


def mount(app, get_store):
    ops = {
        p.stem: import_module(".studio_ops." + p.stem, __package__)
        for p in sorted(Path(studio_ops.__file__).parent.glob("v[1-5][01][0-9].py"))
    }
    for path in sorted(Path(studio_ops.__file__).parent.glob("n[01][0-9][0-9].py")):
        ops[path.stem] = import_module(".studio_ops." + path.stem, __package__)
    for path in sorted(Path(studio_ops.__file__).parent.glob("x[1-6][0-9][0-9].py")):
        ops[path.stem] = import_module(".studio_ops." + path.stem, __package__)
    serial = threading.BoundedSemaphore(1)

    @app.get("/api/studio/catalog")
    def catalog():
        return dict(
            version=VERSION,
            tools=[
                dict(id=k, version=introduced(k), **mod.SPEC) for k, mod in ops.items()
            ],
        )

    @app.get("/api/studio/{pid}/{v}/acceptance")
    def acceptance(pid: str, v: int):
        from .readiness import GATES, report

        store = get_store()
        ctx = Context(store, pid, v, None)
        prev = ctx.latest("n100") or ctx.latest("x601") or {}
        info = prev.get("data", {})
        build = info.get("build", "")
        rows = report(ctx, build or "0" * 64)
        for row, gate in zip(rows, GATES.values()):
            row["criterion"] = gate[3]
        return dict(
            build=build,
            regression=bool(info.get("basis") and info.get("passed")),
            rows=rows,
            public=False,
        )

    @app.get("/api/studio/{pid}/{v}/history")
    def history(pid: str, v: int, op: str = ""):
        store = get_store()
        store.read(pid, v)
        with store.tx() as db:
            schema(db)
            return [
                dict(r)
                for r in db.execute(
                    """select saved,rid,op,version,seq,json_extract(result,'$.summary') as summary,
               json_array_length(files) as count from studio_run where pid=? and v=? and (?='' or op=?) order by seq desc limit 250""",
                    (pid, v, op, op),
                )
            ]

    def load(pid, v, rid):
        with get_store().tx() as db:
            schema(db)
            r = db.execute(
                "select * from studio_run where pid=? and v=? and rid=?", (pid, v, rid)
            ).fetchone()
        if not r:
            raise KeyError()
        return unpack(r)

    @app.get("/api/studio/{pid}/{v}/runs/{rid}")
    def detail(pid: str, v: int, rid: str):
        from .egress8 import check_run

        row = load(pid, v, rid)
        if row["op"] not in {"v102", "n009", "n010", "n011", "n012"}:
            check_run(get_store(), row)
        return row

    @app.get("/api/studio/{pid}/{v}/runs/{rid}/{name}")
    def fetch(pid: str, v: int, rid: str, name: str, download: bool = False):
        p = checked(get_store(), load(pid, v, rid), name, outgoing=True)
        inline = p.suffix.lower() in [
            ".png",
            ".jpg",
            ".jpeg",
            ".svg",
            ".wav",
            ".mp4",
            ".webm",
            ".mp3",
            ".webp",
        ]
        return FileResponse(
            p,
            filename=name if download or not inline else None,
            media_type=None if inline else "application/octet-stream",
        )

    @app.post("/api/studio/{pid}/{v}/run/{op}")
    async def launch(req: Request, pid: str, v: int, op: str):
        if op not in ops:
            raise KeyError()
        files = {}
        if req.headers.get("content-type", "").startswith("application/json"):
            values = await req.json()
        else:
            async with req.form(
                max_files=12, max_fields=8, max_part_size=3 * 1024**2
            ) as form:
                values = json.loads(form.get("input", "{}"))
                for k, f in form.multi_items():
                    if k == "input":
                        continue
                    valid(
                        hasattr(f, "filename") and f.filename and k not in files,
                        "上传字段不匹配",
                    )
                    body = await f.read(40 * 1024**2 + 1)
                    valid(0 < len(body) <= 40 * 1024**2, "文件为空或超过 40 MiB")
                    valid(
                        len(body) + sum(len(x[1]) for x in files.values())
                        <= 96 * 1024**2,
                        "一组上传文件总计至多 96 MiB",
                    )
                    files[k] = (Path(f.filename.replace("\\", "/")).name[:170], body)
        if not serial.acquire(False):
            raise Stale("本机工作室正在执行其他任务，请稍后再试")
        try:
            return await run_in_threadpool(
                execute, get_store(), pid, v, op, values, files, ops
            )
        finally:
            serial.release()
