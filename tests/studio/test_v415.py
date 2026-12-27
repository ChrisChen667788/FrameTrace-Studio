import pytest
from frametrace.studio_ops import v415 as m


def test_d04(fake_ctx):
    d = {f["key"]: f["default"] for f in m.SPEC["fields"]}
    r = m.run(fake_ctx, d)
    assert (
        sum(x["插入帧数"] for x in r["rows"]) == 720
        and r["rows"][1]["顺播映射帧"] == 38550
    )
    assert not m.run(fake_ctx, dict(d, events=[["跳转", 37830]]))["data"]["played"]
    assert m.run(fake_ctx, dict(d, available=False))["warnings"]
    with pytest.raises(ValueError):
        m.run(fake_ctx, dict(d, at=43200))
