import pytest

from frametrace.studio_ops import v303 as op


def test_scene_3(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    t = op.cameras(ctx.project.params, d)
    assert len(t) == 3 and t[1]["eye"][0] == 0
    assert t[0]["eye"][0] == -t[2]["eye"][0]
    with pytest.raises(ValueError):
        op.cameras(ctx.project.params, d | dict(angles=[1, 1]))
