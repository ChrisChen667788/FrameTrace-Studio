import pytest
from frametrace.studio_ops import v216 as op


def test_v216(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    assert (ctx.out / "titanium.svg").read_bytes() != (
        ctx.out / "graphite.svg"
    ).read_bytes()
    assert (
        r["data"]["core_sha256"] != op.run(ctx, dict(d, value=6))["data"]["core_sha256"]
    )
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, low=10))
