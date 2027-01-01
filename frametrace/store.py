"""Single-process local workspace. A completed build never changes its revision."""

import json
import logging
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from os.path import samestat
from uuid import uuid4

from .package import compile_project
from .projects import Project, check, sample
from .storage_profile import open_workspace


class Stale(ValueError):
    pass


class Store:
    def __init__(self, root, *, build_samples=True, seed_samples=True):
        self.root = open_workspace(root)
        self._workspace_stat = self.root.stat()
        self.pool = ThreadPoolExecutor(max_workers=1)
        with self.tx() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS revision(
                 pid TEXT NOT NULL,v INTEGER NOT NULL,body TEXT NOT NULL,reason TEXT NOT NULL,
                 saved TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(pid,v));
                CREATE TABLE IF NOT EXISTS build(
                 pid TEXT NOT NULL,v INTEGER NOT NULL,status TEXT NOT NULL,
                 error TEXT,report TEXT,PRIMARY KEY(pid,v),
                 FOREIGN KEY(pid,v) REFERENCES revision(pid,v));""")
            db.execute(
                "update build set status='error', error='上次服务停止，请重试' where status in ('queued','running')"
            )
            empty = not db.execute("select 1 from revision limit 1").fetchone()
        from . import desk

        desk.initialize(self)
        if empty and seed_samples:
            for name in ("flange", "heat", "panel"):
                pid = self.create(sample(name))
                if build_samples:
                    self.submit(pid, 1)

    @contextmanager
    def tx(self):
        if not samestat(self._workspace_stat, self.root.stat()):
            raise OSError("工作区目录已替换，请检查存储卷并重新启动")
        with (
            closing(sqlite3.connect(self.root / "workspace.sqlite", timeout=8)) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    def listing(self):
        with self.tx() as db:
            return [
                {**dict(r), "archived": bool(r["archived"])}
                for r in db.execute("""
              select pid,v,coalesce((select archived from desk_archive where pid=r.pid),0) archived,json_extract(body,'$.title') title,json_extract(body,'$.kind') kind
              from revision r where v=(select max(v) from revision where pid=r.pid)
              order by (select min(rowid) from revision where pid=r.pid)""")
            ]

    def create(self, project):
        pid = uuid4().hex
        with self.tx() as db:
            db.execute(
                "insert into revision(pid,v,body,reason) values(?,1,?,'创建项目')",
                (pid, project.model_dump_json()),
            )
            from .layers8 import index

            index(db, pid, 1, project)
        return pid

    def read(self, pid, v=None):
        with self.tx() as db:
            row = db.execute(
                "select * from revision where pid=? and (? is null or v=?) order by v desc limit 1",
                (pid, v, v),
            ).fetchone()
            if not row:
                raise KeyError()
            return row["v"], Project.model_validate_json(row["body"])

    def view(self, pid):
        with self.tx() as db:
            hist = [
                dict(r)
                for r in db.execute(
                    "select r.v,reason,saved,status from revision r left join build using(pid,v) where pid=? order by v desc",
                    (pid,),
                )
            ]
            if not hist:
                raise KeyError()
            v = hist[0]["v"]
            body = json.loads(
                db.execute(
                    "select body from revision where pid=? and v=?", (pid, v)
                ).fetchone()[0]
            )
            job = db.execute(
                "select * from build where pid=? and v=?", (pid, v)
            ).fetchone()
        return {
            "pid": pid,
            "v": v,
            "data": Project.model_validate(body).model_dump(),
            "history": hist,
            "flags": check(Project.model_validate(body)),
            "status": job["status"] if job else "draft",
            "error": job and job["error"],
            "report": json.loads(job["report"]) if job and job["report"] else None,
        }

    def save(self, pid, base, p, reason):
        with self.tx() as db:
            return self.save_tx(db, pid, base, p, reason)

    def save_tx(self, db, pid, base, p, reason):
        r = db.execute(
            "select v,body from revision where pid=? order by v desc limit 1",
            (pid,),
        ).fetchone()
        if not r:
            raise KeyError()
        if base != r["v"]:
            raise Stale("其他窗口已保存新版本，请备份草稿后重新加载")
        if p.reference and not (self.root / pid / "assets" / p.reference).is_file():
            raise ValueError("本项目找不到图纸")
        for s in p.shots:
            if s.asset and not (self.root / pid / "assets" / s.asset).is_file():
                raise ValueError("本站项目中找不到素材")
        if Project.model_validate_json(r["body"]) == p:
            return base
        db.execute(
            "insert into revision(pid,v,body,reason) values(?,?,?,?)",
            (pid, base + 1, p.model_dump_json(), reason),
        )
        from .layers8 import index

        index(db, pid, base, Project.model_validate_json(r["body"]))
        index(db, pid, base + 1, p)
        return base + 1

    def submit(self, pid, v):
        version, p = self.read(pid)
        if v != version:
            raise Stale("该版本已更新")
        with self.tx() as db:
            from .desk import current

            current(db, pid, v)
            job = db.execute(
                "select status from build where pid=? and v=?", (pid, v)
            ).fetchone()
            if job and job[0] != "error":
                return
            db.execute(
                "insert or replace into build(pid,v,status) values(?,?,'queued')",
                (pid, v),
            )
        return self.pool.submit(self._run, pid, v, p)

    def _run(self, pid, v, p):
        base = self.root / pid
        stage = base / ("tmp-" + uuid4().hex)
        target = base / str(v)
        with self.tx() as db:
            db.execute(
                "update build set status='running' where pid=? and v=?", (pid, v)
            )
        try:
            if shutil.disk_usage(self.root).free < 128 * 1024**2:
                raise ValueError(
                    "工作盘可用空间不足 128 MiB。旧版本已保留，请释放空间后重试"
                )
            report = compile_project(p, stage, base / "cache", base / "assets")
            with self.tx() as db:
                if (
                    db.execute(
                        "select max(v) from revision where pid=?", (pid,)
                    ).fetchone()[0]
                    != v
                ):
                    late = base / "quarantine"
                    late.mkdir(exist_ok=True, mode=0o700)
                    stage.rename(late / (str(v) + "-" + uuid4().hex))
                    raise Stale("工程已更新，迟到回片已隔离。请对最新版重新生成")
                previous = base / ("interrupted-" + uuid4().hex)
                if target.exists():
                    target.rename(previous)
                try:
                    stage.rename(target)
                except OSError:
                    if previous.exists():
                        previous.rename(target)
                    raise
                db.execute(
                    "update build set status='ready',report=? where pid=? and v=?",
                    (json.dumps(report), pid, v),
                )
        except Exception as exc:
            logging.getLogger(__name__).exception("Build failed for %s r%s", pid, v)
            error = (
                str(exc)
                if isinstance(exc, ValueError)
                else "生成失败，请检查 FFmpeg、字体、建模内核或剩余空间"
            )
            with self.tx() as db:
                db.execute(
                    "update build set status='error',error=? where pid=? and v=?",
                    (error, pid, v),
                )
        finally:
            if stage.is_dir():
                shutil.rmtree(stage)

    def close(self):
        self.pool.shutdown(wait=True)
