import pytest
from frametrace.studio_ops.n076 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n076(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    rows = [dict(frame=1, point="X", xy=[0.5, 1])]
    a = b"frame,point,x,y\n1,X,5,1\n"
    assert diff(rows, a)[0]["error"] == 4.5
    with pytest.raises(ValueError):
        diff(rows, a + b"1,X,2,1\n")
