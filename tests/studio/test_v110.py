import pytest
from frametrace.studio_ops.v110 import *


def test_v110(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.projects import sample

    c.store.create(sample("heat"))
    assert len(run(c, d)["rows"]) == 4
    assert not run(c, dict(q="XXX", history=False))["rows"]
    with pytest.raises(ValueError):
        run(c, dict(q=""))
