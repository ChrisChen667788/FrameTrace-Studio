import pytest
from frametrace.studio_ops.n028 import *


def test_n028(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n025

    a = {"n025": n025.run(c, defaults(n025.SPEC))}
    c.latest = a.get
    a["n028"] = run(c, d)
    p = a["n028"]["data"]
    assert (
        p["shots"] == ["S03", "S04"] and p["layers"] == 6 and len(p["downstream"]) == 3
    )
    assert run(c, d | dict(confirm=p["signature"]))["data"]["checked"]
    with pytest.raises(ValueError):
        run(
            c,
            d | dict(confirm=p["signature"], nodes=[dict(d["nodes"][0], locked=True)]),
        )
    with pytest.raises(ValueError):
        run(c, d | dict(nodes=[dict(d["nodes"][0], depends=["oops"])]))
