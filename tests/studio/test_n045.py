import pytest
from frametrace.studio_ops.n045 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n045(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    c.project = sample("heat")
    r = run(c, d)["data"]["document"]
    assert (
        len(r["cuts"]) == 4 and r["cuts"][1]["sample"] == r["cuts"][0]["frames"] * 2000
    )
    r = build(c, d | dict(brief="独立分镜。\n" * 100))
    assert (
        len(r["cuts"]) == 100
        and len(r["claims"]) == 100
        and r["cuts"][-1]["chapter"] == 6
    )
    with pytest.raises(ValueError):
        build(c, d | dict(brief="素材。\n" * 241))
