import pytest
from frametrace.studio_ops import n078, n079
from frametrace.enterprise8.team import provision


def test_n079(dbctx):
    c = dbctx
    with c.store.tx() as db:
        a, b, d = [
            provision(db, c.pid, "A", s, s) for s in ("maker", "review", "owner")
        ]
    n078.run(
        c, dict(tenant="A", job="J", mode="认领", passcard=a, version=0, minutes=1)
    )

    def submit(key, mode, v, item=b"root"):
        return n079.run(
            c,
            dict(
                job="J",
                version=v,
                passcard=key,
                tenant="A",
                mode=mode,
                reason="OK",
                item=item,
            ),
        )["data"]["state"]

    assert submit(a, "送审", 1) == "送审"
    with pytest.raises(ValueError):
        submit(b, "复审通过", 2, b"edited")
    assert submit(b, "复审通过", 2) == "复审通过"
    assert submit(d, "签发", 3) == "签发"
    with pytest.raises(ValueError):
        submit(d, "签发", 3)
