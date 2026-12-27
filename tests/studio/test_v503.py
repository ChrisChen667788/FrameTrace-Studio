import pytest
from frametrace.studio_ops import v503 as op
from frametrace.production import defaults


def test_v503(dbctx):
    ctx = dbctx
    d = defaults(op.SPEC)
    assert op.run(ctx, d)["rows"][-1]["分类"] == "空闲"
    d["stream"] = b'id: A2\nevent: failed\ndata: {"seq":3}\n\n'.replace(b"\\n", b"\n")
    r = op.run(ctx, d)
    assert r["data"] == dict(events=2, gaps=1, failed=1, accepted=False)
    d["stream"] = b'id: AX\nevent: idle\ndata: {"seq":1}\n\n'.replace(b"\\n", b"\n")
    with pytest.raises(ValueError):
        op.run(ctx, d)
