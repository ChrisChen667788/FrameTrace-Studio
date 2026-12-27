import pytest
from frametrace.studio_ops.v117 import *


def test_v117(dbctx):
    c = dbctx
    d = defaults(SPEC)
    p = c.root / "model.step"
    p.write_bytes(b"payload")
    info = dict(
        format="model.step", artifact=digest(p), audience="A", until="2099-01-01"
    )
    pack(c.out / "test.zip", p, info)
    assert zipfile.ZipFile(c.out / "test.zip").namelist() == [
        "model.step",
        "delivery.json",
    ]
    with pytest.raises(ValueError):
        attest(c, "missing", "A")
    p.write_bytes(b"changed")
    with pytest.raises(ValueError):
        pack(c.out / "test.zip", p, info)
