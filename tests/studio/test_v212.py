import pytest
from frametrace.studio_ops import v212 as op


def test_v212(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    for item in r["data"]["instances"]:
        assert [x + y for x, y in zip(item["exploded"], item["restore"])] == item[
            "home"
        ]
    assert (ctx.out / "exploded.svg").read_text().count("SLIDE") == 2
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, axis=""))
