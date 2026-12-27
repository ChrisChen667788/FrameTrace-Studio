import pytest
from frametrace.studio_ops.v114 import *


def test_v114(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["contrast"] > 4.5 and (c.out / "palette.png").is_file()
    with pytest.raises(ValueError):
        run(c, dict(d, fg=d["bg"]))
