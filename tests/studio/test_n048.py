import pytest
from frametrace.studio_ops.n048 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n048(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n045

    r = n045.run(c, defaults(n045.SPEC) | dict(brief="甲。乙。", chapter=1))
    c.latest = lambda k: r if k == "n045" else None
    assert run(c, d | dict(consent=True))["data"]["sha256"]
    with pytest.raises(ValueError):
        verify(r["data"]["document"], [])
    with pytest.raises(ValueError):
        run(c, d)
