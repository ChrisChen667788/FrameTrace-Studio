import pytest

from frametrace.studio_ops import v308 as op


def test_scene_8(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    box = dict(c=[1, 0, 0], size=[0.8, 1, 1])
    assert op.blocked([2, 0, 0], [0, 0, 0], box)
    assert not op.blocked([4, 0, 0], [2, 0, 0], box)
    with pytest.raises(ValueError):
        op.run(ctx, {"boxes": [dict(c=[0, 0, 0], size=[0, 1, 2])]})
