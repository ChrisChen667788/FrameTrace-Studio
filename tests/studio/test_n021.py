import pytest
from frametrace.studio_ops.n021 import *


def test_n021(fake_ctx):
    c = fake_ctx
    d = json.loads(compact(defaults(SPEC)))
    r = run(c, d)["data"]
    assert r["targets"]["C02"]["hits"][0]["line"] == 3
    p = run(c, d | dict(body=DEMO + "\f\f" + DEMO))["data"]
    assert p["blank"] == [2] and len(p["targets"]["C01"]["hits"]) == 2
    with pytest.raises(ValueError):
        run(c, d | dict(claims=d["claims"] * 2))
