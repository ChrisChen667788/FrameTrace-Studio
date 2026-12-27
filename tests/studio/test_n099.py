import pytest
from frametrace.studio_ops import n099 as op
from frametrace.production import defaults


def test_blind(fake_ctx):
    d = dict(defaults(op.SPEC), build="a" * 64)
    d["cases"][0].update(prompt="b" * 64, ours="c" * 64, other="d" * 64)
    r = op.run(fake_ctx, d)
    fake_ctx.latest = lambda k: r
    score = dict(
        ok=True, retries=0, quality=70, minutes=4, cost=150, errors=0, value=100
    )
    record = dict(id="A", A=score, B=score, judge="Q", note="N")
    record[r["data"]["order"]["A"]] = dict(score, value=79)
    d.update(action="判分", reviews=[record])
    t = op.run(fake_ctx, d)
    assert t["rows"][0]["记录达线"] and not t["data"]["passed"]
    record["A"]["ok"] = False
    assert not op.run(fake_ctx, d)["rows"][0]["记录达线"]
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, build="1" * 64))
