import pytest
from frametrace.studio_ops import n086 as op
from frametrace.production import defaults
from frametrace.studio_ops import v204


def test_geometry(fake_ctx):
    def part(n):
        v204.run(fake_ctx, dict(steps=[dict(D=30, L=n)], hole=0))
        return (fake_ctx.out / "shaft.glb").read_bytes()

    d = dict(
        defaults(op.SPEC),
        source="Tripo-1",
        ticket="B1",
        rough=part(42),
        final=part(41),
        span=41,
    )
    assert not op.run(fake_ctx, d)["data"]["engineering"]
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, span=40))
