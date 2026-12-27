import pytest
from frametrace.studio_ops.n025 import *


def test_n025(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["after"]["Cout"][0] == 40
    for dd in [
        dict(value=0),
        dict(limit=37),
        dict(fixed=False),
        dict(formula=[dict(d["formula"][0], left="delta")]),
        dict(formula=[dict(d["formula"][0], unit="°C")]),
    ]:
        with pytest.raises(ValueError):
            run(c, d | dd)
