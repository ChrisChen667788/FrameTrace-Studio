import pytest
from frametrace.studio_ops.v510 import *


def test_v510(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, dict(prompt="检查多阶轴"))["route"] == "v204" and route(
        "open shaft", "cad"
    )[0] == ["v204"]
    for s in [
        "别查台阶轴",
        "never open shaft",
        "turn on transition",
        "运镜和表盘",
        "xxx",
    ]:
        assert "route" not in run(c, dict(prompt=s))
