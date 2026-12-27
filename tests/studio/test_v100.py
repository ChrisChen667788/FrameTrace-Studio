import pytest
from frametrace.studio_ops.v100 import *


def test_v100(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert len(run(c, d)["rows"]) == 2 and (c.out / "brief.md").exists()
    with pytest.raises(ValueError):
        run(c, dict(d, goal=" "))
