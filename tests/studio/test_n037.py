import pytest
from frametrace.studio_ops.n037 import *


def test_n037(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    assert run(c, d)["data"]["items"][1]["id"] == "B02"
    with pytest.raises(ValueError):
        run(c, dict(d, parts=[BOM[0], BOM[1] | dict(drive=70)]))
