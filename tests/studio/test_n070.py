import pytest
from frametrace.studio_ops.n070 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n070(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    doc = dict(chapters=[[0, "<a>"]], at=10)
    assert "missing=true" in playlist(doc, "a", False) and "&lt;a&gt;" in playlist(
        doc, "a", True
    )
    with pytest.raises(ValueError):
        playlist(doc | {"at": -1}, "a", True)
