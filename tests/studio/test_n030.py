import pytest
from frametrace.studio_ops.n030 import *


def test_n030(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n029 as s

    a = {}
    c.latest = a.get
    for text, bad in [
        (s.DEMO, False),
        (s.DEMO.replace("140±0.1", "140"), True),
        (s.DEMO + "\nthickness=17±0.1", True),
    ]:
        a["n029"] = s.run(c, dict(defaults(s.SPEC), body=text))
        assert bool(run(c, d)["data"]["issues"]) == bad
