import pytest
from frametrace.studio_ops.n003 import *


def test_n003(dbctx):
    c = dbctx
    d = defaults(SPEC)
    r = run(c, d)
    assert (
        len(r["rows"]) == 2
        and "图纸标注尺寸" not in (c.out / "routes.json").read_text()
    )
    with pytest.raises(ValueError):
        run(c, {"cases": d["cases"] * 2})
