import pytest
from frametrace.studio_ops.n046 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n046(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n045

    r = build(c, defaults(n045.SPEC) | dict(brief="第一句。第二句。"))
    o = edit(
        r, [dict(id="C001", action="拆镜", frame=30), dict(id="C001", action="合镜")]
    )
    assert o["frames"] == r["frames"] and len(o["cuts"]) == 2
    with pytest.raises(ValueError):
        edit(r, [dict(id="C002", action="锁定"), dict(id="C001", action="删除")])
    with pytest.raises(ValueError):
        run(c, d)
