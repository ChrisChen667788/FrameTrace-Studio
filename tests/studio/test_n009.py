import pytest
from frametrace.studio_ops.n009 import *


def test_n009(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.workbench import execute, checked
    from frametrace.studio_ops import v100, v102

    r = execute(c.store, c.pid, 1, "v100", {}, {}, {"v100": v100})
    assert checked(c.store, r, "brief.md").is_file()
    v102.run(c, dict(hash=r["files"][0]["sha256"], action="撤回", proof="缺授权"))
    assert run(c, d)["rows"][0]["受限"]
    with pytest.raises(ValueError):
        checked(c.store, r, "brief.md")
