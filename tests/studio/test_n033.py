import pytest
from frametrace.studio_ops.n033 import *


def test_n033(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    for k in FAMILIES:
        assert run(c, dict(d, family=k))["data"]["features"]
    with pytest.raises(ValueError):
        run(c, dict(d, locks={"thickness": 16}, edits={"thickness": 17}))
