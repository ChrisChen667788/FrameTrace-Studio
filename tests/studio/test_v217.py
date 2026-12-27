import pytest
from frametrace.studio_ops import v217 as op


def test_v217(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from PIL import Image, PngImagePlugin
    import io

    b = io.BytesIO()
    tags = PngImagePlugin.PngInfo()
    tags.add_text("note", "private")
    Image.new("RGBA", (200, 100), "yellow").save(b, "PNG", pnginfo=tags)
    d.update(photo=b.getvalue(), confirm=True, rects=[[0, 0, 10, 10], [5, 5, 15, 15]])
    assert op.run(ctx, d)["data"]["masked"] == 175
    with Image.open(ctx.out / "redacted.png") as im:
        assert (
            not im.info
            and im.getpixel((14, 14)) == (19, 29, 38)
            and im.getpixel((15, 15)) == (255, 255, 0)
        )
    for rects in [[], [[2, 3, 201, 6]]]:
        with pytest.raises(ValueError):
            op.run(ctx, dict(d, rects=rects))
