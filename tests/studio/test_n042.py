import pytest
from frametrace.studio_ops.n042 import *


def test_n042(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    assert run(c, d)["data"]["offset_mm"] > 0
    with pytest.raises(ValueError):
        run(c, dict(d, value=101))
