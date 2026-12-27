import pytest
from frametrace.studio_ops.n055 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n055(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = dict(sha256="ok", rig=make(c.project.params, KEYS, "柔和停靠"))
    v = dict(clear=True, trace=r["rig"]["track"], rig="ok")
    assert len(window(r, v, d | {"start": 7, "count": 3})) == 3
    with pytest.raises(ValueError):
        window(r, v | {"clear": False}, d)
