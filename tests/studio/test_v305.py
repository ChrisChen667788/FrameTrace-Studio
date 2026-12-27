import pytest

from frametrace.studio_ops import v305 as op


def test_scene_5(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d | dict(azimuth=0))
    assert r["data"]["key_mm"] == [0, -336, 210]
    assert (ctx.out / "lighting.png").stat().st_size > 1000
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(power=float("nan")))
