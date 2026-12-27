import pytest
from frametrace.studio_ops.n044 import *


def test_n044(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n033, n034, n035

    a = {}
    c.latest = a.get
    c.file = lambda k, n: c.out / n
    for m in (n033, n034, n035):
        a[m.__name__[-4:]] = m.run(c, defaults(m.SPEC))
    with pytest.raises(ValueError):
        run(c, d)
    d.update(engineering="A", visual="B", rights="C", until="2099-01-01", consent=True)
    assert run(c, d)["data"]["shell"]
    with pytest.raises(ValueError):
        audit((c.out / "part.glb").read_bytes())
