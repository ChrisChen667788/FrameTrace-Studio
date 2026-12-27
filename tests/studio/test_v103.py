import pytest
from frametrace.studio_ops.v103 import *


def test_v103(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert run(c, dict(additional="f" * 64))["data"]["restricted"] == 1
    with pytest.raises(ValueError):
        run(c, dict(additional="abcd"))
