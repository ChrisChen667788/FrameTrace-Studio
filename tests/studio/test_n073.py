import pytest
from frametrace.studio_ops.n073 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n073(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    rig = make(c.project.params, KEYS, "匀速")
    out = exchange(rig, d | {"shift": [1, 2, 3]})
    assert out["keys"][0]["x"] == pytest.approx(1 - rig["track"][0]["eye"][2] / 10)
    with pytest.raises(ValueError):
        exchange(rig, d | {"shift": [1]})
