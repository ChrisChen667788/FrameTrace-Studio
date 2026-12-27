import pytest
from frametrace.studio_ops.n034 import *


def test_n034(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n033

    a = {}
    c.latest = a.get
    a["n033"] = n033.run(c, defaults(n033.SPEC))
    assert run(c, d)["data"]["report"]["solids"] == 1
    with pytest.raises(ValueError):
        run(c, dict(d, select="unknown"))
