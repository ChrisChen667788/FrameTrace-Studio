import pytest
from frametrace.studio_ops.v109 import *


def test_v109(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["state"] == "受理"
    assert run(c, dict(d, known="2026-02-01T00:03:00+08:00"))["data"]["state"] == "完成"
    with pytest.raises(ValueError):
        run(c, dict(d, event="2026-01-01"))
