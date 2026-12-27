import pytest
from frametrace.studio_ops.v112 import *


def test_v112(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.projects import sample

    c.project = sample("heat")
    r = run(c, dict(d, allow=True))
    assert (
        len(c.store.read(r["project_id"])[1].shots) == 2 and len(c.project.shots) == 4
    )
    with pytest.raises(ValueError):
        run(c, dict(d, allow=True, shots="S02,S02"))
