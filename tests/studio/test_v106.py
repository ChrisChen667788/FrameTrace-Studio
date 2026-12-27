import pytest
from frametrace.studio_ops.v106 import *


def test_v106(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert (
        run(c, d)["data"]["cold_out"] == 50
        and run(c, dict(d, cc=2))["data"]["cold_out"] == 40
    )
    for change in (dict(steady=False), dict(cc=0), dict(hot=45)):
        with pytest.raises(ValueError):
            run(c, {**d, **change})
