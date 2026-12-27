import pytest
from frametrace.studio_ops.n039 import *


def test_n039(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)

    from frametrace.studio_ops import n037, n038

    a = {}
    c.latest = a.get
    d1 = defaults(n037.SPEC)
    a["n037"] = n037.run(
        c,
        dict(
            d1,
            parts=[
                n037.BOM[0],
                n037.BOM[1]
                | dict(
                    offset=[-50, 0, 0],
                    joint="slider",
                    axis="x",
                    drive=100,
                    limits=[0, 100],
                ),
            ],
        ),
    )
    a["n038"] = n038.run(c, dict(defaults(n038.SPEC), frames=2))
    assert len(run(c, d)["data"]["hits"]) == 1
    with pytest.raises(ValueError):
        run(c, dict(d, clearance=-1))
