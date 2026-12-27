import pytest
from frametrace.studio_ops.n022 import *


def test_n022(fake_ctx):
    c = fake_ctx
    d = json.loads(compact(defaults(SPEC)))
    from frametrace.studio_ops import n021

    src = n021.run(c, defaults(n021.SPEC))
    cache = {"n021": src}
    c.latest = cache.get
    cache["n022"] = run(c, d)
    src["data"]["signature"] = "new"
    assert len(run(c, d)["data"]["affected"]) == 2
    with pytest.raises(ValueError):
        run(c, d | dict(bindings=d["bindings"] * 2))
