import pytest
from frametrace.studio_ops.v118 import *


def test_v118(dbctx):
    c = dbctx
    d = defaults(SPEC)
    with c.store.tx() as db:
        table(db)
        db.execute("insert into studio_clearance values(?,1,'A','{}',null)", (c.pid,))
    d.update(token="A", reason="用途改变", confirm=True)
    assert run(c, d)["data"]["token"] == "A"
    with pytest.raises(ValueError):
        run(c, d)
