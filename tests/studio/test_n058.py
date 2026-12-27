import pytest
from frametrace.studio_ops.n058 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n058(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    f = c.out / "x.wav"
    save(f, b"\x01\x10" * 6000)
    d.update(until="2099-12-31", ok=True, actor="tester", wav1=f.read_bytes())
    lines = [dict(id="S01-01", samples=4000, key="a")]
    assert pick(lines, d)[0][0]["extra"] == 1
    with pytest.raises(ValueError):
        pick(lines, d | {"wav3": d["wav1"]})
