import pytest
from frametrace.studio_ops import v204 as op


def test_v204(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from math import pi

    r = op.run(ctx, d)
    assert r["data"]["volume_mm3"] == pytest.approx(
        pi / 4 * (24 * 24 * 24 + 38 * 38 * 8 + 30 * 30 * 32 - 10 * 10 * 64)
    )
    assert (ctx.out / "shaft.glb").read_bytes()[:4] == b"glTF"
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, hole=25))
