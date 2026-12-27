import pytest
from frametrace.studio_ops import v205 as op


def test_v205(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from math import pi

    r = op.run(ctx, d)
    assert r["data"]["volume_mm3"] == pytest.approx(
        120 * 78 * 12 - pi * (8**2 * 8 + 5**2 * 12)
    )
    assert r["rows"][0]["孔底 Z"] == 4
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, holes=d["holes"] * 2))
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, t=8))
