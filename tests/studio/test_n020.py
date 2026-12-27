import pytest
from frametrace.studio_ops.n020 import *


def test_n020(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = run(c, d)["data"]
    assert run(c, d | dict(manifest=compact(r)))["data"] == r
    r["state"]["frame"] = 9
    with pytest.raises(ValueError):
        run(c, d | dict(manifest=compact(r)))
