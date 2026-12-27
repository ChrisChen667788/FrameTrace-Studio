import pytest
from frametrace.studio_ops import v202 as op


def test_v202(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert not op.run(ctx, d)["data"]["match"]
    d["unit"] = True
    assert op.run(ctx, d)["data"]["match"] and (ctx.out / "dimensions.json").is_file()
    assert not op.run(ctx, dict(d, right={}))["data"]["match"]
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, left={"extra": 1}))
