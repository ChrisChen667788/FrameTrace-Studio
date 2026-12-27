import pytest
from frametrace.studio_ops import v506 as op
from frametrace.production import defaults


def test_v506(dbctx):
    ctx = dbctx
    d = defaults(op.SPEC)
    from frametrace.studio_ops import v502, v505

    v502.run(ctx, defaults(v502.SPEC))
    v505.run(ctx, dict(defaults(v505.SPEC), checked=True, reason="账单一"))
    assert op.run(ctx, d)["data"]["disputed"] == 0
    r = op.run(ctx, dict(d, file=b"order,paid\nORDER-01,800\nOTHER,23\n"))
    assert r["data"]["disputed"] == 2 and r["rows"][0]["账单减本地分"] == 200
    assert op.run(ctx, dict(d, lines=[]))["rows"][0]["状态"] == "供应商缺单"
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, lines=d["lines"] * 2))
