import pytest

from frametrace.studio_ops import v307 as op


def test_scene_7(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert not op.run(ctx, dict(margin=0, lower=0))["data"]["bad"]
    assert op.run(ctx, d | dict(lower=30))["warnings"]
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(margin=-1))
