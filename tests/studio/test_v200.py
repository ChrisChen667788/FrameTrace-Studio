from frametrace.studio_ops import v200 as op


def test_v200(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert not op.run(ctx, d)["data"]["eligible"]
    d["checker"] = "林工"
    assert op.run(ctx, d)["data"]["eligible"]
    assert (
        len(
            op.run(ctx, dict(d, pages=[dict(page=1, rev="C")], unit="未知"))["warnings"]
        )
        == 3
    )
