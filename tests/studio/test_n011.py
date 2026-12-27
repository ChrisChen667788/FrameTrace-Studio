import pytest
from frametrace.studio_ops.n011 import *


def test_n011(dbctx):
    c = dbctx
    d = defaults(SPEC)
    with c.store.tx() as db:
        schema(db)
        db.execute(
            "insert into outbound8(pid,status,hashes) values(?,'已放行','[]')", (c.pid,)
        )
    d.update(recipient="A", proof="P")
    with pytest.raises(ValueError):
        run(c, d | dict(action="收到回执"))
    for n, k in enumerate(["登记副本", "通知停用", "收到回执"]):
        assert len(run(c, d | dict(action=k))["rows"]) == n + 1
