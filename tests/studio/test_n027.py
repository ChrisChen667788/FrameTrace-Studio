import pytest
from frametrace.studio_ops.n027 import *


def test_n027(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["rows"][0]["可见事件数"] == 1
    for dd in [
        dict(ticket="Q9"),
        dict(scenes=[dict(d["scenes"][1], cut=d["scenes"][0]["cut"])]),
    ]:
        with pytest.raises(ValueError):
            run(c, d | dd)
