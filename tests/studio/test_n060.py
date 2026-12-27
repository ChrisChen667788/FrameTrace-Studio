import pytest
from frametrace.studio_ops.n060 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n060(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    rows = [dict(id="S01-01", first_sample=10000, end=8, samples=6000, text="示意图")]
    assert align(rows, d["anchors"], {})[0]["corrected"] == 5
    with pytest.raises(ValueError):
        align(rows, d["anchors"], dict(takes=[dict(id="S01-01", samples=0)]))
