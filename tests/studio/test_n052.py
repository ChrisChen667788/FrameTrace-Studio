import pytest
from frametrace.studio_ops.n052 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n052(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n050

    c.project = sample("heat")
    o = compile_overlay(c, defaults(n050.SPEC))
    state = {
        "n050": {"data": {"overlay": o}},
        "n051": {"data": {"ready": True, "key": fingerprint(o)}},
    }
    c.latest = state.get
    assert run(c, {"frames": 2})["data"]["frames"] == 2
    state["n051"]["data"]["ready"] = False
    with pytest.raises(ValueError):
        run(c, {"frames": 2})
