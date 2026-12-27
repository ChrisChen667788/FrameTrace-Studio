import pytest
from frametrace.studio_ops.n053 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n053(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = run(c, d)["data"]["rig"]
    assert len(r["track"]) == 72 and r["track"][36]["at"] == pytest.approx(
        v300.anchor(c.project.params, 1)
    )
    assert make(c.project.params, d["keys"], "滑动变焦")["track"][-1][
        "lens"
    ] == pytest.approx(56 * 2.35 / 3.6)
    with pytest.raises(ValueError):
        make(c.project.params, d["keys"][:1], "匀速")
