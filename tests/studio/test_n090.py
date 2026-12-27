import pytest
from frametrace.studio_ops import n090 as op
from frametrace.production import defaults


def test_change(fake_ctx):
    d = defaults(op.SPEC)
    r = op.run(fake_ctx, d)["data"]
    assert (
        r["proposal"]["after"] == 18
        and not r["written"]
        and fake_ctx.project.params["thickness"] == 16
    )
    assert r["digest"] != op.run(fake_ctx, dict(d, window="W2"))["data"]["digest"]
    for part in ("18", "18 孔", "18 mm 或 15 mm"):
        with pytest.raises(ValueError):
            op.run(fake_ctx, dict(d, phrase=part))
