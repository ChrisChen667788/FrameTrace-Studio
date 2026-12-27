import pytest
from frametrace.studio_ops.n005 import *


def test_n005(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert run(c, d)["rows"]
    p = c.project.model_copy(update=dict(title="新名"))
    a = issue(c.store, c.pid, 1, p)
    with pytest.raises(ValueError):
        finish(c.store, c.pid, 1, a["token"], "accept", "审阅")
    assert finish(c.store, c.pid, 1, a["token"], "accept") == 2
    with pytest.raises(ValueError):
        finish(c.store, c.pid, 1, a["token"], "accept")
    assert c.store.read(c.pid)[1] == p
