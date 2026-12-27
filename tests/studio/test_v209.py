import pytest
from frametrace.studio_ops import v209 as op


def test_v209(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    r = op.run(ctx, d)
    assert r["rows"][1]["数量"] == 2 and r["data"]["world"][-1]["pos"] == [-20, 0, 22]
    with pytest.raises(ValueError):
        op.resolve([dict(d["parts"][0], parent="LEFT"), d["parts"][1]])
    with pytest.raises(ValueError):
        op.resolve([*d["parts"][:2], dict(d["parts"][2], box=[1, 2, 3])])
