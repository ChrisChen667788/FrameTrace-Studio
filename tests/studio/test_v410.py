import pytest
from frametrace.studio_ops import v410 as m


def test_dark():
    raw = b"".join(bytes([n]) * (64 * 36) for n in [255, 0, 255, 255, 4, 5])
    assert m.dark(raw, 6, 32) == [[1, 2], [4, 6]]
    with pytest.raises(ValueError):
        m.dark(raw[:-1], 6, 32)
