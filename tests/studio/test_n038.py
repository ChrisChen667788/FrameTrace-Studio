import pytest
from frametrace.studio_ops.n038 import *


def test_n038(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n037

    a = n037.run(c, defaults(n037.SPEC))
    c.latest = lambda k: a
    q = run(c, d)["data"]["frames"][-1]
    assert q["B02"]["drive"] == 45 and q["C03"]["xyz"][0] == pytest.approx(
        50 + 40 / math.sqrt(2)
    )
    with pytest.raises(ValueError):
        run(c, dict(d, frames=1))
