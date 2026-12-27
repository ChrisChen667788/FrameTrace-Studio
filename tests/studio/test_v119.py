import pytest
from frametrace.studio_ops.v119 import *


def test_v119(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["resume"]["target"] == "thickness"
    with pytest.raises(ValueError):
        run(c, dict(d, offset=1))
