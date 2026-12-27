import pytest

from frametrace.studio_ops import v312 as op


def test_scene_12(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from io import BytesIO

    def image(color="white"):
        stream = BytesIO()
        op.Image.new("RGB", (100, 100), color).save(stream, "PNG")
        return stream.getvalue()

    assert op.run(ctx, d | dict(image=image()))["data"]["bright"] == 100
    with pytest.raises(ValueError):
        op.run(ctx, d | dict(floor=90, ceil=80))
    with pytest.raises(ValueError):
        op.picture(b"bad")
