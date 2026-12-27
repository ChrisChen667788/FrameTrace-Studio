import pytest
from frametrace.studio_ops.n032 import *


def test_n032(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n029, n030, n031

    a = {}
    c.latest = a.get
    for m in (n029, n030, n031):
        a[m.__name__[-4:]] = m.run(c, defaults(m.SPEC))
    assert "params" not in run(c, d)["data"]
    assert run(c, dict(d, accept=True))["data"]["approved"]
    with pytest.raises(ValueError):
        run(c, dict(d, reviewer="operator-A"))
