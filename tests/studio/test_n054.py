import pytest
from frametrace.studio_ops.n054 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n054(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    tri = [([0, 0, 1], [1, 0, 0], [0, 1, 0])]
    assert hit([0.1, 0.2, 2], [0.1, 0.2, 0], tri) and not hit([1, 1, 2], [1, 1, 0], tri)
    rig = make(c.project.params, KEYS, "匀速")
    assert len(audit(rig["track"], [0, 0, 0], [], d)) == 72
    with pytest.raises(ValueError):
        audit(rig["track"], [0, 0, 0], [], d | {"a": 72})
