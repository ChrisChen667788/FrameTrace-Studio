import pytest
from frametrace.studio_ops.v507 import *


def test_v507(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["enabled"]
    assert not run(c, dict(d, action="停用"))["data"]["enabled"]
    for changes in [
        dict(protocol="2.0"),
        dict(permissions=["network"]),
        dict(plugin="other"),
    ]:
        with pytest.raises(ValueError):
            run(c, {**d, **changes})
