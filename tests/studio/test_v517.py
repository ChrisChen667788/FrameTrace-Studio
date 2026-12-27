import pytest
from frametrace.studio_ops.v517 import *


def test_v517(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["database_ok"]
    with c.store.tx() as db:
        db.execute(
            "insert into studio_run(pid,v,op,rid,inputs,result,files,version) values(?,1,'v100','R','{}','{}',?,'1')",
            (c.pid, compact([dict(name="brief.md", sha256="a" * 64)])),
        )
    assert run(c, d)["warnings"]
