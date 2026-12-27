import pytest

from frametrace.studio_ops import v317 as op


def test_scene_17(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert op.luminance("#ffffff") == pytest.approx(1)
    r = op.run(ctx, d | dict(size=24))
    assert r["rows"][0]["字段"] == "size"
    s = (ctx.out / "style.json").read_bytes()
    assert op.run(ctx, d | dict(preset=s))["data"]["style"]["size"] == 24
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(ink=d["base"]))
