import pytest
from frametrace.studio_ops.n015 import *


def test_n015(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.projects import sample

    p = sample("heat")
    c.pid = c.store.create(p)
    p.shots[1].narration = "修订旁白"
    c.v = c.store.save(c.pid, 1, p, "改音")
    c.project = p
    r = run(c, d)["data"]
    assert r["changed"] == ["voice/S02"] and r["downstream"] == ["shot/S02"]
