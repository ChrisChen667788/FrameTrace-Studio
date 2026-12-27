import pytest
from frametrace.studio_ops.n075 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n075(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    x = dict(cuts=[1001, 1009], start=1001, end_exclusive=1055)
    assert ranges(x, "Sample")[1]["source_frame"] == 8
    with pytest.raises(ValueError):
        ranges(x, "../abc")
