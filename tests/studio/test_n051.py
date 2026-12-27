import pytest
from frametrace.studio_ops.n051 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n051(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    c.project = sample("heat")
    o = compile_overlay(
        c, defaults(__import__("frametrace.studio_ops.n050", fromlist=["SPEC"]).SPEC)
    )
    assert not problems(o, d["zones"])
    assert (
        problems(o, [dict(name="图标", rect=[64, 88, 100, 160], start=9, end=13)])[0][
            "首个问题帧"
        ]
        == 9
    )
    with pytest.raises(ValueError):
        problems(o, [dict(rect=[3, 4, 1, 2])])
