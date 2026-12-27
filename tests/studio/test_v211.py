import pytest
from frametrace.studio_ops import v211 as op


def test_v211(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    assert (
        len(r["rows"]) == 1
        and r["rows"][0]["起始里程 mm"] == 68
        and r["rows"][0]["终止里程 mm"] == 120
    )
    assert not op.run(ctx, dict(d, delta=[68, 0, 0]))["rows"]
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, delta=[0, 0, 0]))
