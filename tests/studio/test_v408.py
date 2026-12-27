import pytest
from frametrace.studio_ops import v408 as m


def test_edges():
    r = dict(shots=[dict(frames=80, end_frame=80), dict(frames=80, start_frame=80)])
    assert m.edges(r, 1, 8) == (72, 80, 88)
    with pytest.raises(ValueError):
        m.edges(r, 2, 8)
    with pytest.raises(ValueError):
        m.edges(r, 1, 27)
