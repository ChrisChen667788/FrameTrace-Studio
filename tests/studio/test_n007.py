import pytest
from frametrace.studio_ops.n007 import *


def test_n007(dbctx):
    c = dbctx
    d = defaults(SPEC)
    d.update(target="8", media=b"preview")
    assert run(c, d)["data"]["usable"]
    p = c.project.model_copy(deep=True)
    p.params["hole_count"] = 6
    c.store.save(c.pid, 1, p, "调整")
    assert not run(c, d)["data"]["selection"]
    assert (c.out / "quarantine.bin").read_bytes() == b"preview"
