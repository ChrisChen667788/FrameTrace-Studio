import pytest
from frametrace.studio_ops import n097 as op
from frametrace.production import defaults


def test_users(fake_ctx):
    d = dict(defaults(op.SPEC), build="a" * 64)
    r = op.run(fake_ctx, d)
    fake_ctx.latest = lambda k: r
    d.update(
        action="判分",
        events=[
            dict(
                user=x, task="复建", receipt=x, ok=True, assisted=False, critical=False
            )
            for row in d["matrix"]
            for x in row["users"]
        ],
    )
    assert op.run(fake_ctx, d)["data"]["passed"]
    d["events"][1]["critical"] = True
    assert not op.run(fake_ctx, d)["data"]["passed"]
    d["events"].append(d["events"][0])
    with pytest.raises(ValueError):
        op.run(fake_ctx, d)
