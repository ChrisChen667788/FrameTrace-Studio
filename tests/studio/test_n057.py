import pytest
from frametrace.studio_ops.n057 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n057(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = annotate(
        [dict(text="20千瓦", read="20千瓦")], {"20": "二十", "20千瓦": "二十千瓦"}
    )[0]
    assert r["proposed"] == "二十千瓦" and len(r["terms"]) == 1
    with pytest.raises(ValueError):
        annotate([], {"": "a"})
