import pytest
from frametrace.studio_ops.v113 import *


def test_v113(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.projects import sample

    c.project = sample("heat")
    assert run(c, dict(d, lock=True))["data"]["locked"]
    assert "声轨" not in run(c, dict(d, edit="字幕"))["data"]["targets"]
    with pytest.raises(ValueError):
        run(c, dict(d, shot="S21"))
