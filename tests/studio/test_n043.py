import pytest
from frametrace.studio_ops.n043 import *


def test_n043(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n042

    a = n042.run(c, defaults(n042.SPEC))
    c.latest = lambda k: a
    c.file = lambda k, n: c.out / n
    assert run(c, d)["data"]["passed"]
    b = BytesIO()
    Image.new("RGB", (900, 900), "white").save(b, "PNG")
    assert not run(c, dict(d, file=b.getvalue()))["data"]["passed"]
