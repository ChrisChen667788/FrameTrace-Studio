import pytest
from frametrace.studio_ops.n056 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n056(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    im = Image.new("RGB", (640, 360))
    assert paint(im, [0.5, 0.5], "孔", 12).getbbox()
    with pytest.raises(ValueError):
        paint(im, [0, 0], "孔", 3)
