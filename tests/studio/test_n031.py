import pytest
from frametrace.studio_ops.n031 import *


def test_n031(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n029, n030

    a = {}
    c.latest = a.get
    for m in (n029, n030):
        a[m.__name__[-4:]] = m.run(c, defaults(m.SPEC))
    assert run(c, d)["data"]["state"] == "review"
    assert run(c, dict(d, params={}))["data"]["state"] == "hold"
