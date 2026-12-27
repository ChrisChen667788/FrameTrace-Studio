import pytest
from frametrace.studio_ops.n068 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n068(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    q = dict(sha256="a")
    i = dict(qa=fingerprint(q), issues=[])
    x = dict(master="a", review=fingerprint(i), until=None)
    accept(q, x, i)
    with pytest.raises(ValueError):
        accept(q | {"sha256": "b"}, x, i)
