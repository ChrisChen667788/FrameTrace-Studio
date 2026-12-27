import pytest
from frametrace.studio_ops.v102 import *


def test_v102(dbctx):
    c = dbctx
    d = defaults(SPEC)
    d.update(hash="b" * 64, proof="纸质凭据", action="允许展示", until="2099-01-01")
    assert run(c, d)["data"]["state"] == "允许展示"
    assert run(c, dict(d, action="撤回"))["data"]["state"] == "已撤回"
    with pytest.raises(ValueError):
        run(c, dict(d, until="2020-01-01"))
