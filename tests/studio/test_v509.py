import pytest
from frametrace.studio_ops.v509 import *


def test_v509(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from unittest.mock import patch

    with patch.dict(os.environ, {"ARK_API_KEY": "synthetic-do-not-export"}):
        r = run(c, d)
        assert (
            "synthetic-do-not-export"
            not in str(r) + (c.out / "availability.json").read_text()
        )
        assert (
            next(x for x in r["rows"] if x["路线"] == "火山方舟")["状态"]
            == "已声明，未联调"
        )
    with pytest.raises(ValueError):
        run(c, dict(provider="unknown"))
