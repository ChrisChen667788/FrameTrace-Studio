import pytest
from frametrace.studio_ops.n061 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n061(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    r = dict(shots=[dict(id="a", start_frame=0, end_frame=36)], sha256="a")
    doc = dict(
        independent=False,
        cuts=[
            dict(source="a", id=f"C{i}", offset=0, frames=36, start=i * 36)
            for i in range(10)
        ],
    )
    a = graph(doc, r, d, [])
    for i in range(10):
        b = graph(doc, r, d | {"grades": {f"C{i}": 0.1}}, [])
        assert sum(m["signature"] != n["signature"] for m, n in zip(a, b)) == 1
    with pytest.raises(ValueError):
        graph(doc, r, d, [dict(start=34, end=37)])
