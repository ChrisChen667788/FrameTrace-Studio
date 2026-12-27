import pytest
from frametrace.studio_ops.n040 import *


def test_n040(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n033, n034, n035, n037, n038

    a = {}
    c.latest = a.get
    c.file = lambda k, n: c.out / n
    for m in (n033, n034, n035, n037, n038):
        a[m.__name__[-4:]] = m.run(c, defaults(m.SPEC))
    assert run(c, d)["data"]["max_abs_error"] < 1e-5
    a.pop("n037")
    with pytest.raises(ValueError):
        run(c, d)
