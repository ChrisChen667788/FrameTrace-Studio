from types import SimpleNamespace
import pytest
from frametrace.projects import sample


@pytest.fixture
def fake_ctx(tmp_path):
    root, out = tmp_path / "base", tmp_path / "studio"
    root.mkdir()
    out.mkdir()

    def missing(*args):
        raise ValueError("尚未生成此文件")

    return SimpleNamespace(
        store=None,
        pid="a" * 32,
        v=1,
        project=sample("flange"),
        root=root,
        out=out,
        report=None,
        latest=lambda op: None,
        file=missing,
    )


@pytest.fixture
def dbctx(fake_ctx, tmp_path):
    from frametrace.store import Store
    import sqlite3
    from frametrace.workbench import schema
    import json

    root = tmp_path / "empty"
    root.mkdir()
    with sqlite3.connect(root / "workspace.sqlite") as db:
        db.execute(
            "create table revision(pid text,v integer,body text,reason text,saved text,primary key(pid,v))"
        )
        db.execute(
            "insert into revision values(?,1,?,'基线','2026-01-01')",
            (fake_ctx.pid, fake_ctx.project.model_dump_json()),
        )
    service = Store(root)
    with service.tx() as db:
        schema(db)
    fake_ctx.store = service
    fake_ctx.root = service.root / fake_ctx.pid / "1"
    fake_ctx.root.mkdir(parents=True)
    yield fake_ctx
    service.close()
