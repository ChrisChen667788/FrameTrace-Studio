import pytest

from frametrace.studio_ops import v301 as op


def test_scene_1(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}

    with pytest.raises(ValueError):
        op.run(ctx, d)
    raw = b"test"
    (ctx.root / "model.glb").write_bytes(raw)
    ctx.report = {"passed": True, "sha256": {"model.glb": op.digest(raw)}}
    assert op.base(ctx, d, [])["base"] == op.palette["钛银"]
    with pytest.raises(ValueError):
        op.base(ctx, d | {"rough": 0}, [])
