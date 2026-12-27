import pytest
from frametrace.studio_ops import v401 as m


def test_duration():
    assert m.allocate([120, 240, 120], 1440) == [360, 720, 360]
    assert m.allocate([1440, 240], 1800) == [1440, 360]
    with pytest.raises(ValueError):
        m.allocate([360, 240], 599)
    with pytest.raises(ValueError):
        m.allocate([360, 240], 2881)
