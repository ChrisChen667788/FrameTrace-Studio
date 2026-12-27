import pytest
from frametrace.studio_ops import v207 as op


def test_v207(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)["data"]
    assert r["cold"] == pytest.approx([0.028, 0.072]) and min(r["hot"]) < 0.002
    assert op.run(ctx, dict(d, temp=20))["data"]["hot"] == r["cold"]
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, chain=[dict(d["chain"][0], unit="in"), d["chain"][1]]))
