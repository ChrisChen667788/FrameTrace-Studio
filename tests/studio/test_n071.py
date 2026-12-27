import pytest
from frametrace.studio_ops.n071 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n071(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    c.project = sample("heat")
    r = sheets(c, d["questions"], "学员")
    assert (
        list(r) == ["practice.html"]
        and d["questions"][0]["answer"] not in r["practice.html"]
    )
    with pytest.raises(ValueError):
        sheets(c, [d["questions"][0] | {"key": "bad"}], "讲师")
