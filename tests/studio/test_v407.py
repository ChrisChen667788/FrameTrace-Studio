import pytest
from frametrace.studio_ops import v407 as m


def test_paint():
    d = dict(x=600, y=200, w=200, h=100)
    assert "between(n,13,20)" in m.paint(dict(start=13, end=21), d)
    with pytest.raises(ValueError):
        m.paint({}, dict(d, y=500))
