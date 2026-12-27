import pytest
from frametrace.studio_ops.n024 import *


def test_n024(fake_ctx):
    c = fake_ctx
    d = json.loads(compact(defaults(SPEC)))
    from frametrace.studio_ops import n021, n022, n023

    a = {}
    c.latest = a.get
    for mod in [n021, n022, n023]:
        x = defaults(mod.SPEC)
        if mod == n023:
            x.update(reviewer="r", until="2099-12-31")
        a[mod.__name__.split(".")[-1]] = mod.run(c, x)
    assert len(run(c, d)["rows"]) == 2
    with pytest.raises(ValueError):
        run(c, d | dict(audience="公开"))
    a["n023"]["data"]["decisions"]["C01"]["audience"] = "公开"
    assert run(c, d | dict(audience="公开"))["data"]["removed"] == 1
    assert "50 °C" not in (c.out / "lecture.md").read_text()
    a["n021"]["data"]["signature"] = "new"
    with pytest.raises(ValueError):
        run(c, d)
