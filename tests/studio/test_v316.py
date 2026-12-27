from frametrace.studio_ops import v316 as op


def test_scene_16(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from io import BytesIO

    def raw(color):
        b = BytesIO()
        op.Image.new("RGB", (50, 50), color).save(b, "PNG")
        return b.getvalue()

    d.update(
        base=raw("white"), mask=raw("white"), A=raw("white"), B=raw("black"), okB=True
    )
    assert op.run(ctx, d)["data"]["accepted"] == "原片"
    assert op.run(ctx, d | dict(take="B"))["data"]["accepted"] == "原片"
    assert op.run(ctx, d | dict(okA=True))["data"]["accepted"] == "A"
