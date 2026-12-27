import pytest
from frametrace.studio_ops.n006 import *


def test_n006(dbctx):
    c = dbctx
    d = defaults(SPEC)
    d["state"] = dict(d["state"], selection="hole_count", caret=42)
    run(c, d)
    assert run(c, d | dict(action="取回"))["data"]["state"] == d["state"]
    run(c, d | dict(action="移除"))
    with pytest.raises(ValueError):
        run(c, d | dict(action="取回"))
