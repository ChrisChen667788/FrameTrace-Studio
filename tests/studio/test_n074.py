import pytest
from frametrace.studio_ops.n074 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n074(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n073

    r = make(c.project.params, KEYS, "匀速")
    x = exchange(r, defaults(n073.SPEC) | {"shift": [30, -1, 5]})
    assert len(compare(r, x, 1920, 1)) == 24 * 72
    x["keys"][6]["yaw"] += 3
    with pytest.raises(ValueError):
        compare(r, x, 1920, 1)
