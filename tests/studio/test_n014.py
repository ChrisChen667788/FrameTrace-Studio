import pytest
from frametrace.studio_ops.n014 import *


def test_n014(dbctx):
    c = dbctx
    d = defaults(SPEC)
    d.update(number="X-043", origin="客户图纸")
    assert run(c, d)["rows"][0]["unit"] == "mm"
    with pytest.raises(ValueError):
        run(c, d | dict(state="已复核"))
    assert run(c, d | dict(state="已复核", review="YES"))["data"] != run(c, d)["data"]
