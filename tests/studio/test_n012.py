import pytest
from frametrace.studio_ops.n012 import *


def test_n012(dbctx):
    c = dbctx
    d = defaults(SPEC)
    raw = b"pixels"
    c.project.reference = hashlib.sha256(raw).hexdigest() + ".png"
    d.update(source=raw, apply=True)
    assert run(c, d)["summary"] == "已重连"
    assert run(c, d)["summary"] == "原件完好"
    with pytest.raises(ValueError):
        run(c, d | dict(source=b"new"))
