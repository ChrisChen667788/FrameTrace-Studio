import pytest
from frametrace.studio_ops.n029 import *


def test_n029(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    assert not run(c, d)["data"]["issues"]
    for extra in ["\nprojection=third", "\nhole_type=blind", "\nunit=in"]:
        assert run(c, dict(d, body=DEMO + extra))["data"]["issues"]
