import pytest
from frametrace.studio_ops.n063 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n063(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    nodes = [dict(source=1, start=0, frames=2)]
    pcm, s = tracks(nodes, [dict(start=1, end=2, label="x")], b"x" * 12000)
    assert len(pcm) == 8000 and "00:00:00,042" in s
    with pytest.raises(ValueError):
        tracks(nodes, [], b"x" * 100)
