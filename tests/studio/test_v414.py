import pytest
from frametrace.studio_ops import v414 as m


def test_align():
    items = [(4, 10, "a"), (50, 80, "b")]
    assert m.adjust(items, 100, 0, 10)[1] == (55, 88, "b")
    for shift in [(-10, 0), (0, 40)]:
        with pytest.raises(ValueError):
            m.adjust(items, 100, *shift)
