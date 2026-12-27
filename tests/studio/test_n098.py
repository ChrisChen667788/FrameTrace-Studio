import pytest
from frametrace.studio_ops import n098 as op
from frametrace.production import defaults


def test_audit(fake_ctx):
    h = "b" * 64
    j = "a" * 64
    d = dict(defaults(op.SPEC), build=h, expert="A")
    d["mine"][0]["sha"] = h
    d["power"][0].update(old=h, new=j, rebuild=j)
    d["power"].append(dict(d["power"][0], old=j, affected=False, id="A"))
    d["finance"][0].update(source=h, display=h, quiz=h)
    d["finance"].append(dict(d["finance"][0], role="讲师", id="B"))
    assert op.run(fake_ctx, d)["data"]["passed"]
    d["finance"][0]["at"] = 20
    assert not op.run(fake_ctx, d)["data"]["passed"]
    d["mine"][0]["tol"] = 1
    with pytest.raises(ValueError):
        op.run(fake_ctx, d)
