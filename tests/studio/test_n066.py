import pytest
from frametrace.studio_ops.n066 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n066(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    qa = dict(issues=[], frames=12)
    assert merge(qa, [(0, 3, "4kW")], d | {"required": ["4MW"]})
    with pytest.raises(ValueError):
        merge(qa, [], d | {"marks": [dict(frame=13)]})
