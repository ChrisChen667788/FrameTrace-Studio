import pytest
from frametrace.studio_ops import v208 as op


def test_v208(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from frametrace.studio_ops import v204

    v204.run(ctx, {"steps": [{"D": 30, "L": 41}], "hole": 0})
    b = (ctx.out / "shaft.glb").read_bytes()
    r = op.run(ctx, dict(d, model=b, source="Tripo 毛坯"))
    assert r["data"]["scale"] is None and r["rows"][0]["局部包围尺寸 mm"] == "未核准"
    r = op.run(ctx, dict(d, model=b, source="已核尺度", basis="图纸 A"))
    assert len(r["rows"]) == 1 and r["rows"][0]["局部包围尺寸 mm"] != "未核准"
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, model=b[:80]))
