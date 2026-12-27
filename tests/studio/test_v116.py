import pytest
from frametrace.studio_ops.v116 import *


def test_v116(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert parties("A", "B") == ("A", "B")
    with pytest.raises(ValueError):
        parties("A", " a ")
    with pytest.raises(ValueError):
        run(c, dict(d, author="A", reviewer="B", confirmed=True, audience="内部"))
