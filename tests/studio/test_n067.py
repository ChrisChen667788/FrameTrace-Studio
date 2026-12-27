import pytest
from frametrace.studio_ops.n067 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n067(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    q = dict(issues=[], until=None, sha256="aa")
    i = dict(qa=fingerprint(q), issues=[])
    d.update(
        editor="a",
        reviewer="b",
        receipt="A",
        **{f"c{k}": True for k in range(len(CHECKS))},
    )
    assert approve(q, i, d)["scope"] == "内部审片"
    with pytest.raises(ValueError):
        approve(q, i | {"issues": [1]}, d)
