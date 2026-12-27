import pytest
from frametrace.studio_ops import n077, n080
from frametrace.enterprise8.team import provision


def test_n080(dbctx):
    c = dbctx
    with c.store.tx() as db:
        key = provision(db, c.pid, "A", "Mark", "owner")
    d = dict(tenant="A", passcard=key)
    n077.run(c, d)
    assert n080.run(c, d)["data"]["count"] == 1
    with c.store.tx() as db:
        db.execute("update ft8_log set actor='?'")
    with pytest.raises(ValueError):
        n080.run(c, d)
