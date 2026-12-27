import pytest
from frametrace.studio_ops.v108 import *


def test_v108(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["warnings"]
    d["edges"][0]["permit"] = "P-08"
    assert not run(c, d)["warnings"]
    with pytest.raises(ValueError):
        run(c, dict(d, ports=d["ports"][:1]))
