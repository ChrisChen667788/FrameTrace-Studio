import pytest
from frametrace.studio_ops.n026 import *


def test_n026(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["rows"][0]["长度"] == 100
    for dd in [
        dict(walls=[dict(id="r", bounds=[50, -1, 52, 1])]),
        dict(routes=[dict(d["routes"][0], vector=[-1, 0])]),
    ]:
        with pytest.raises(ValueError):
            run(c, d | dd)
