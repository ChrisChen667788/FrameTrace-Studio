import pytest
from frametrace.studio_ops.v516 import *


def test_v516(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    a = dict(status="ok", score=79, seconds=50, budget=3, source="f" * 64)
    pair = dict(case="test", A=a, B=dict(a, status="failed"))
    assert compare([pair])[1]["failedB"] == 1 and compare([pair])[1]["A"] == 1
    for p in [[], [pair, pair], [dict(pair, B={})], [dict(pair, B=dict(a, budget=5))]]:
        with pytest.raises(ValueError):
            compare(p)
