import pytest
from frametrace.studio_ops.n069 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n069(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    x = mapping([dict(start_frame=0, end_frame=240)], d)
    assert x["combined"] == 480 and x["segments"][-1][-1] == 135
    with pytest.raises(ValueError):
        mapping([dict(start_frame=0, end_frame=100)], d)
