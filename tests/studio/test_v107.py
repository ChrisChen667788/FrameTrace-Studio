import pytest
from frametrace.studio_ops.v107 import *


def test_v107(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["rows"][-1] == {"节点": "dT", "结果": 10, "单位": "K"}
    d["nodes"][-1]["op"] = "+"
    with pytest.raises(ValueError):
        run(c, d)
    d["nodes"][-1]["a"] = "dT"
    with pytest.raises(ValueError):
        run(c, d)
