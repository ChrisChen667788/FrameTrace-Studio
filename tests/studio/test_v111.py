import pytest
from frametrace.studio_ops.v111 import *


def test_v111(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert (
        run(c, d)["data"]["seconds"] == 19
        and "讲义 P2" in (c.out / "lesson.md").read_text()
    )
    with pytest.raises(ValueError):
        run(c, dict(d, seconds=4))
