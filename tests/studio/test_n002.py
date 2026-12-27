import pytest
from frametrace.studio_ops.n002 import *


def test_n002(dbctx):
    c = dbctx
    d = defaults(SPEC)
    a = run(c, d)
    assert len(a["rows"]) == 2 and "route" not in a
    assert run(c, dict(prompt="取消选择"))["data"]["stopped"]
    assert run(c, dict(prompt="查装配干涉"))["route"] == "v210"
    with pytest.raises(ValueError):
        run(c, dict(prompt=" "))


def test_external_fulfilment():
    from frametrace.studio_ops.v510 import route

    assert not route("把装配清单用快递寄出去", "cad")[0]
