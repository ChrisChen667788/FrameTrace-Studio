import pytest
from frametrace.studio_ops import n088 as op
from frametrace.production import defaults
import io, wave


def sample(n):
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setparams((1, 2, 48000, 0, "NONE", "NONE"))
        f.writeframes((n.to_bytes(2, "little") + b"\0\0") * 8000)
    return b.getvalue()


def test_ab(fake_ctx):
    d = dict(defaults(op.SPEC), a=sample(600), b=sample(700), consent=True)
    for r in d["votes"]:
        r.update(ticket="Q", version="1", clarity=5)
    d["votes"][0]["errors"] = 1
    assert op.run(fake_ctx, d)["data"]["pick"] == "b"
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, b=d["a"]))
