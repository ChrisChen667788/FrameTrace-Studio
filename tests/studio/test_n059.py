import pytest
from frametrace.studio_ops.n059 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n059(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    rows = [dict(id=str(i), start=i, end=i + 1, key=str(i)) for i in range(30)]
    pcm = b"ab" * 1900
    data = [
        (
            dict(
                id=str(i),
                key=str(i),
                until="2099-01-01",
                sha256=hashlib.sha256(pcm).hexdigest(),
            ),
            pcm,
        )
        for i in (15, 16, 17)
    ]
    out = splice(b"y" * 120000, rows, data)
    assert (
        out[:60000] == b"y" * 60000
        and out[72000:] == b"y" * 48000
        and out.count(pcm) == 3
    )
    with pytest.raises(ValueError):
        splice(out, rows, data[::-1])
