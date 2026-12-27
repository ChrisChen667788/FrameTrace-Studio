import pytest
from frametrace.studio_ops.n035 import *


def test_n035(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n033, n034

    a = {}
    c.latest = a.get
    c.file = lambda k, n: c.out / n
    for f in ("flange", "panel", "shaft", "mount", "gasket"):
        a["n033"] = n033.run(c, dict(defaults(n033.SPEC), family=f))
        a["n034"] = n034.run(c, defaults(n034.SPEC))
        assert run(c, d)["data"]["passed"]
    obs, box = measured(c.out / "part.step")
    obs[-1]["x"] += 2
    assert not inspect(a["n033"]["data"], obs, box, 0.001)[2]
