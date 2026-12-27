import pytest
from frametrace.studio_ops.v105 import *


def test_v105(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = run(c, d)
    assert len(r["warnings"]) == 2 and not r["data"]["clear"]
    d["claims"][0]["since"] = "2029-01-01"
    with pytest.raises(ValueError):
        run(c, d)
