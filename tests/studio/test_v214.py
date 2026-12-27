import pytest
from frametrace.studio_ops import v214 as op


def test_v214(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert op.run(ctx, d)["data"]["tip"] == pytest.approx([400, 125])
    assert op.run(ctx, dict(d, value=10))["data"]["angle_deg"] == 405
    assert op.run(ctx, dict(d, value=0))["data"]["angle_deg"] == 135
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, divisions=5.5))
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, value=11))
