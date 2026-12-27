import pytest
from frametrace.studio_ops.n036 import *


def test_n036(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n033, n034, n035

    a = {}
    c.latest = a.get
    c.file = lambda k, n: c.out / n
    for m in (n033, n034, n035):
        a[m.__name__[-4:]] = m.run(c, defaults(m.SPEC))
    assert not run(c, d)["data"]["manufacturing_approved"]
    with pytest.raises(ValueError):
        run(c, dict(d, limits={"X": 2}))
