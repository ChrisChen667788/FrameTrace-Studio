import pytest
from frametrace.studio_ops.n050 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n050(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    c.project = sample("heat")
    o = run(c, d)["data"]["overlay"]
    assert draw(o, 0).getbbox()[2] < draw(o, 36).getbbox()[2]
    with pytest.raises(ValueError):
        compile_overlay(c, d | {"cut": "bad"})
