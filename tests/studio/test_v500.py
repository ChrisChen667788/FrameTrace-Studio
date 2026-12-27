import pytest
from frametrace.studio_ops import v500 as op
from frametrace.production import defaults


def test_v500(dbctx):
    ctx = dbctx
    d = defaults(op.SPEC)
    r = op.run(ctx, d)
    assert r["rows"][0]["可认领"] == "制作"
    with op.transaction(ctx) as db:
        entry = op.role(db, ctx.pid, d["name"])
        assert op.can(entry, "制作", entry["until"] - 1) and not op.can(
            entry, "制作", entry["until"]
        )
        assert not op.can(entry, "交付", entry["until"] - 1)
    assert op.run(ctx, dict(d, action="撤销"))["rows"][0]["状态"] == "已撤销"
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, days=0))
