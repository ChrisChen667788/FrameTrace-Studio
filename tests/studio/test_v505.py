import pytest
from frametrace.studio_ops import v505 as op
from frametrace.production import defaults


def test_v505(dbctx):
    ctx = dbctx
    d = defaults(op.SPEC)
    from frametrace.studio_ops import v502

    original = defaults(v502.SPEC)
    v502.run(ctx, original)
    d.update(checked=True, reason="账单第 7 行")
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, amount=801))
    assert op.run(ctx, d)["data"]["available"] == 9400
    again = op.run(ctx, d)["data"]
    assert again["replay"] and again["paid"] == 600
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, amount=500))
    v502.run(ctx, dict(original, order="VOID"))
    cancel = op.run(
        ctx, dict(d, order="VOID", amount=0, action="撤单", reason="未提交")
    )
    assert cancel["data"]["held"] == 0 and cancel["data"]["available"] == 9400
