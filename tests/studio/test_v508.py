import pytest
from frametrace.studio_ops.v508 import *


def test_v508(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.studio_ops import v507

    cfg = defaults(v507.SPEC)
    with pytest.raises(ValueError):
        run(c, d)
    v507.run(c, cfg)
    assert len(run(c, d)["rows"]) == 3
    v507.run(c, dict(cfg, action="停用"))
    with pytest.raises(ValueError):
        run(c, d)
    assert (c.out / "plot.png").exists()
