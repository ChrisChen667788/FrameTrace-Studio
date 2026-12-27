import pytest
from frametrace.studio_ops.n018 import *


def test_n018(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n017

    a = n017.run(c, dict(source=b"q", source_name="f.md", volume="A"))
    c.latest = lambda k: a
    d.update(target=b"q", target_name="h.md", apply=True)
    assert run(c, d)["data"]["mapping"] == {"f.md": "h.md"}
    with pytest.raises(ValueError):
        run(c, d | dict(target=b"r", target_name="f.md"))
