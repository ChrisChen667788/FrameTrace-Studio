import pytest

from frametrace.studio_ops import v315 as op


def test_scene_15(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d | dict(boxes=[[0, 0, 0.05, 0.05]]))
    assert 0 < r["data"]["coverage"] < 1
    with op.Image.open(ctx.out / "protect.png") as mask:
        assert mask.getpixel((1, 1)) == 255
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(frame=280))
