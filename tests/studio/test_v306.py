import pytest

from frametrace.studio_ops import v306 as op


def test_scene_6(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    f = dict(frame=1, lens=50, eye=[0, 0, 500], at=[0, 0, 0])
    r = op.focus(f, d)
    assert r["近界 mm"] < 500 < r["远界 mm"]
    assert op.focus(f | dict(eye=[0, 0, 20000]), d)["远界 mm"] == "∞"
    with pytest.raises(ValueError):
        op.focus(f | dict(eye=[0, 0, 30]), d)
