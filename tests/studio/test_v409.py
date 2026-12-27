import pytest
from frametrace.studio_ops import v409 as m


def test_patch():
    d = dict(label="试阅", fg="#000000", bg="#ffffff")
    img = m.patch(d)
    assert img.getpixel((1025, 42))[3] == 255 and not img.getpixel((200, 100))[3]
    with pytest.raises(ValueError):
        m.patch(dict(d, fg="#eeeeee"))
