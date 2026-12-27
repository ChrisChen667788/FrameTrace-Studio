import pytest
from frametrace.studio_ops.v101 import *


def test_v101(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    b = io.BytesIO()
    Image.new("RGB", (32, 15)).save(b, "PNG")
    assert examine(b.getvalue(), "图.png")["features"]["宽"] == 32
    with pytest.raises(ValueError):
        examine(b"bad", "图.png")
