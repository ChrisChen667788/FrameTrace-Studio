from frametrace.studio_ops import v203 as op


def test_v203(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert op.run(ctx, d)["rows"][1]["剩余 mm"] == 4
    assert len(op.run(ctx, dict(d, section={"A": 3, "B": 12}))["warnings"]) == 2
