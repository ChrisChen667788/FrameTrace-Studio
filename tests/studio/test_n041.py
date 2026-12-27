import pytest
from frametrace.studio_ops.n041 import *


def test_n041(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n033, n034, n035

    a = {}
    c.latest = a.get
    c.file = lambda k, n: c.out / n
    for m in (n033, n034, n035):
        a[m.__name__[-4:]] = m.run(c, defaults(m.SPEC))
    assert run(c, d)["data"]["binary"]
    with pytest.raises(ValueError):
        run(c, dict(d, finish="other"))
