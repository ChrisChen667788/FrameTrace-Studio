import pytest
from frametrace.studio_ops import n091 as op
from frametrace.production import defaults
import io
from PIL import Image


def test_lease(dbctx):
    buf = io.BytesIO()
    Image.new("RGB", (80, 80), "white").save(buf, format="PNG")
    d = dict(defaults(op.SPEC), consent=True)
    assert op.run(dbctx, d)["data"]["epoch"] == 1
    d.update(event="预览", image=buf.getvalue(), revision=1)
    op.run(dbctx, d)
    with Image.open(dbctx.out / "redacted.png") as img:
        assert img.getpixel((0, 0)) == (0, 0, 0) and img.getpixel((51, 0)) == (
            255,
            255,
            255,
        )
    with pytest.raises(ValueError):
        op.run(dbctx, dict(d, window="W2"))
    op.run(dbctx, dict(d, event="失焦"))
    with pytest.raises(ValueError):
        op.run(dbctx, d)
