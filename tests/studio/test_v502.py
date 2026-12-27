import pytest
from frametrace.studio_ops import v502 as op
from frametrace.production import defaults


def test_v502(dbctx):
    ctx = dbctx
    d = defaults(op.SPEC)
    r = op.run(ctx, d)
    assert not r["data"]["replay"] and r["data"]["available"] == 9200
    assert op.run(ctx, d)["data"]["replay"]
    for args in [
        dict(d, hold=801),
        dict(d, order="SECOND", hold=9201),
        dict(d, limit=20000),
        dict(d, hold=123.4),
    ]:
        with pytest.raises(ValueError):
            op.run(ctx, args)
    assert op.run(ctx, dict(d, order="SECOND", hold=9200))["data"]["available"] == 0
