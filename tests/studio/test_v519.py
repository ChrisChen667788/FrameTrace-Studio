import pytest
from frametrace.studio_ops.v519 import *


def test_v519(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.workbench import execute
    from frametrace.studio_ops import v100

    r = execute(c.store, c.pid, 1, "v100", {}, {}, {"v100": v100})
    assert run(c, d)["rows"][0]["可读件"] == 1
    (c.store.root / c.pid / "studio" / r["rid"] / "brief.md").unlink()
    assert run(c, d)["data"]["issues"]
