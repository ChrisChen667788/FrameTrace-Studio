import pytest
from frametrace.studio_ops.n064 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n064(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    equal(["a", "b"], ["a", "b"])
    with pytest.raises(ValueError, match="差异帧 1"):
        equal(["a", "b"], ["a", "c"])
