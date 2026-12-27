import pytest

from frametrace.studio_ops import v311 as op


def test_scene_11(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert op.run(ctx, d)["data"]["bad"] == 0
    assert op.run(ctx, d | dict(fault="故意镜像"))["data"]["bad"] == 84
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(length=0))
