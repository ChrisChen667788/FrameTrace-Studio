import pytest
from PIL import Image

from frametrace.studio_ops import v314 as op


def test_scene_14(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from io import BytesIO

    def raw(im):
        a = BytesIO()
        im.save(a, "PNG")
        return a.getvalue()

    im = Image.new("RGB", (10, 10))
    d["base"] = raw(im)
    im.putpixel((4, 4), (255, 0, 0))
    im.putpixel((1, 1), (0, 255, 0))
    assert op.run(ctx, d | dict(candidate=raw(im)))["data"]["outside"] == 1
    with pytest.raises(ValueError):
        op.rect([0.5, 0.5, 0.1, 0.8], (10, 10))
