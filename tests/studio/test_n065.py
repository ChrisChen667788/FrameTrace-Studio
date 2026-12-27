import pytest
from frametrace.studio_ops.n065 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n065(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert len(inspect_track(bytes(6), [0] * 6000, [(0, 5, "a")], 4)) == 3
    assert not inspect_track(b"y" * 6, [300] * 6000, [(0, 6, "a")], 2)
    with pytest.raises(ValueError):
        inspect_track(bytes(6), [], [], 2)
