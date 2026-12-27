import pytest
from frametrace.studio_ops.n023 import *


def test_n023(fake_ctx):
    c = fake_ctx
    d = json.loads(compact(defaults(SPEC)))
    from frametrace.studio_ops import n021, n022

    a = {}
    c.latest = a.get
    a["n021"] = n021.run(c, defaults(n021.SPEC))
    a["n022"] = n022.run(c, defaults(n022.SPEC))
    d.update(reviewer="r", until="2099-12-31")
    assert len(run(c, d)["rows"]) == 2
    d["decisions"][0]["use"] = "实证"
    with pytest.raises(ValueError):
        run(c, d)
