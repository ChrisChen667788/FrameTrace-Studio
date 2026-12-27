import pytest
from frametrace.studio_ops import v501 as op
from frametrace.production import defaults


def test_v501(dbctx):
    ctx = dbctx
    d = defaults(op.SPEC)
    from frametrace.studio_ops import v500
    from concurrent.futures import ThreadPoolExecutor

    v500.run(ctx, defaults(v500.SPEC))

    def claim():
        try:
            return op.run(ctx, d)["data"]["token"]
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        f = [pool.submit(claim) for _ in range(2)]
        claims = list(filter(None, [v.result() for v in f]))
    assert len(claims) == 1
    renew = dict(d, action="续约", token=claims[0])
    new = op.run(ctx, renew)["data"]["token"]
    with pytest.raises(ValueError):
        op.run(ctx, renew)
    assert not op.run(ctx, dict(renew, action="释放", token=new))["data"]["active"]
    v500.run(ctx, dict(defaults(v500.SPEC), action="撤销"))
    with pytest.raises(ValueError):
        op.run(ctx, d)
