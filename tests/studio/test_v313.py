import pytest

from frametrace.studio_ops import v313 as op


def test_scene_13(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert op.indices(84, 9)[-1] == 83
    assert op.indices(3, 3) == [0, 1, 2]
    with pytest.raises(ValueError):
        op.indices(4, 6)
    with pytest.raises(ValueError):
        op.run(ctx, d)
