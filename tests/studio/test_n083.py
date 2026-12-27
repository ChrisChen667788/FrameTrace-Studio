import pytest
from frametrace.studio_ops import n083 as op
from frametrace.production import defaults


def test_cost(dbctx):
    d = dict(defaults(op.SPEC), slots=1)
    run = lambda **kw: op.run(dbctx, dict(d, **kw))["data"]
    assert run() == run(action="受理未知")
    with pytest.raises(ValueError):
        run(order="second")
    with pytest.raises(ValueError):
        run(action="实付", amount=303, receipt="R")
    assert run(action="实付", amount=105, receipt="R") == run(
        action="实付", amount=105, receipt="R"
    )
    assert run(order="second")["free"] == 1595
    with pytest.raises(ValueError):
        run(order="second", action="实付", receipt="R")
