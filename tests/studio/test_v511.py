import pytest
from frametrace.studio_ops.v511 import *


def test_v511(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["patch"] == {"thickness": 18.0} and run(
        c, dict(line="thickness 1 inch")
    )["patch"] == {"thickness": 25.4}
    for s in [
        "厚度 2 cm 还是 20 mm",
        "不要改厚度 20mm",
        "厚度 -22mm",
        "厚度 22",
        "厚度 20mm 外径",
    ]:
        with pytest.raises(ValueError):
            run(c, dict(line=s))
