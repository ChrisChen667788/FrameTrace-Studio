import pytest

from frametrace.studio_ops import v310 as op


def test_scene_10(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    assert r["rows"][0]["frame"] == 1001 and not r["data"]["ue_verified"]
    assert op.ue([10, 20, 30], [0, 0, 0]) == [-3, 1, 2]
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(start=1.5))
