import pytest
from frametrace.studio_ops.n004 import *


def test_n004(dbctx):
    c = dbctx
    d = defaults(SPEC)
    raw = b"cad|v204|shaft|stepped shaft" + bytes([10]) + b"cad|MISS|xyz|xyz"
    s = hashlib.sha256(raw).hexdigest()
    r = run(c, dict(sheet=raw, expected=s))
    assert not r["data"]["passed"] and r["data"]["outside"]["en"]["hits"] == 1
    with pytest.raises(ValueError):
        run(c, dict(sheet=raw + b".", expected=s))
