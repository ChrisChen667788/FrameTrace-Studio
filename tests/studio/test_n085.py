import pytest
from frametrace.studio_ops import n085 as op
from frametrace.production import defaults


def test_route(fake_ctx):
    d = defaults(op.SPEC)
    x = dict(d["routes"][0], provider="GPT Image", score=100, access="交互")
    d["routes"].append(x)
    assert op.run(fake_ctx, d)["data"]["pick"]["渠道"] == "本地"
    assert (
        op.run(fake_ctx, dict(d, scope="允许脱敏外发"))["data"]["pick"]["渠道"]
        == "GPT Image"
    )
    assert op.run(fake_ctx, dict(d, routes=[x]))["data"]["pick"] is None
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, routes=[dict(x, passed=2)]))
