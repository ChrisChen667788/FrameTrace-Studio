import pytest

from frametrace.studio_ops import v309 as op


def test_scene_9(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert op.run(ctx, d | dict(limit=1))["data"]["bad"] > 0
    t = op.get(ctx)
    t["track"][2]["frame"] = 3
    with pytest.raises(ValueError):
        op.check(t)
