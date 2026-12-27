import pytest
from frametrace.studio_ops import v213 as op


def test_v213(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    assert r["data"]["solids"] == 5 and (ctx.out / "assembly.step").exists()
    with pytest.raises(ValueError):
        op.run(ctx, dict(parts=d["parts"] + [dict(d["parts"][0], id="double")]))
