import pytest
from frametrace.studio_ops.n077 import run
from frametrace.enterprise8.team import provision


def test_n077(dbctx):
    c = dbctx
    with c.store.tx() as db:
        body = provision(db, c.pid, "A", "Max", "maker")
    d = dict(tenant="A", passcard=body)
    assert run(c, d)["data"]["role"] == "maker"
    with pytest.raises(ValueError):
        run(c, dict(d, tenant="B"))
    with c.store.tx() as db:
        provision(db, c.pid, "A", "Max", "revoke")
    with pytest.raises(ValueError):
        run(c, d)
