import pytest
from frametrace.studio_ops.v115 import *


def test_v115(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["bbox"][0] >= 128
    with pytest.raises(ValueError):
        run(c, dict(d, line="过长" * 90))
