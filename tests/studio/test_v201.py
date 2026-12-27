import pytest
from frametrace.studio_ops import v201 as op


def test_v201(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)["data"]
    assert r["complete"] and r["fields"]["hole_count"] == 8
    assert not op.run(ctx, dict(d, text=d["text"].replace("mm", "") + " 外径 130"))[
        "data"
    ]["complete"]
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, drawing=b"<broken"))
