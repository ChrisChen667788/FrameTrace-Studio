import pytest
from frametrace.studio_ops import v218 as op


def test_v218(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from frametrace.studio_ops import v209

    d["confirm"] = True
    with pytest.raises(ValueError):
        op.run(ctx, d)
    p = v209.run(ctx, dict(parts=v209.SAMPLE))
    ctx.latest = lambda op: p
    r = op.run(ctx, d)
    assert (
        r["data"]["solids"] == 2
        and b"LEFT" not in (ctx.out / "envelope.step").read_bytes()
    )
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, allow=["GUIDE"]))
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, allow=[]))
