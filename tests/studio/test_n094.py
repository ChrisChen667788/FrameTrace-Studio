import pytest
from frametrace.studio_ops import n094 as op
from frametrace.production import defaults


def test_plugin(dbctx):
    d = defaults(op.SPEC)
    op.run(dbctx, d)
    assert op.run(dbctx, dict(d, action="运行"))["rows"][0]["params"] > 0
    with pytest.raises(ValueError):
        op.run(dbctx, dict(d, manifest=dict(d["manifest"], metrics=["file"])))
    with pytest.raises(ValueError):
        op.run(dbctx, dict(d, manifest=dict(d["manifest"], version=2)))
    op.run(dbctx, dict(d, action="禁用"))
    with pytest.raises(ValueError):
        op.run(dbctx, dict(d, action="运行"))
