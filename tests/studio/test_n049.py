import pytest
from frametrace.studio_ops.n049 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n049(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    c.project = sample("heat")
    x = run(c, d)
    assert len(x["data"]["affected"]) == 4
    c.latest = lambda k: x if k == "n049" else None
    assert not run(c, d)["data"]["affected"]
    with pytest.raises(ValueError):
        identity(THEME | {"text": "x"})
