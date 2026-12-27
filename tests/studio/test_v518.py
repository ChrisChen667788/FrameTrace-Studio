import pytest
from frametrace.studio_ops.v518 import *


def test_v518(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("readme.md", "普通内容")
        z.writestr("a/.env", "restricted")
        z.writestr("workspace/private.sqlite", "file")
    assert len(scan(buf.getvalue())) == 2 and "private" not in str(scan(buf.getvalue()))
    with pytest.raises(ValueError):
        scan(b"unknown")
