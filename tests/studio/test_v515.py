import pytest
from frametrace.studio_ops.v515 import *


def test_v515(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = run(c, d)
    assert r["data"]["languages"]["en"]["hits"] == 2 and not r["data"]["qualified"]
    with pytest.raises(ValueError):
        run(c, dict(cases=d["cases"] * 2))
    with pytest.raises(ValueError):
        run(c, dict(cases=[]))
