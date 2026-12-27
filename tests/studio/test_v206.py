import pytest
from frametrace.studio_ops import v206 as op


def test_v206(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    assert len(r["rows"]) == 8 and r["rows"][0]["X"] == 54
    assert r["data"]["volume_mm3"] < op.run(ctx, dict(d, slot=0))["data"]["volume_mm3"]
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, rim=30))
