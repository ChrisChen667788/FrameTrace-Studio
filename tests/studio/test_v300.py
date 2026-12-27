import pytest

from frametrace.studio_ops import v300 as op


def test_scene_0(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)["data"]["track"]
    assert len(r) == 84 and r[0]["eye"] != r[-1]["eye"]
    for f in r:
        assert op.project(f, f["at"]) == pytest.approx([0.5, 0.5])
    for x in [{"target": 9}, {"lens": 0}]:
        with pytest.raises(ValueError):
            op.run(ctx, d | x)
