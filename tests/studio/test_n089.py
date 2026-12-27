import pytest
from frametrace.studio_ops import n089 as op
from frametrace.production import defaults
import struct, wave, io


def test_latency(fake_ctx):
    b = io.BytesIO()
    with wave.open(b, "wb") as f:
        f.setparams((2, 2, 16000, 0, "NONE", "NONE"))
        f.writeframes(
            b"".join(
                struct.pack("<hh", 4000 if 30 <= t < 38 else 0, 4000 if t < 52 else 0)
                * 160
                for t in range(200)
            )
        )
    d = dict(defaults(op.SPEC), audio=b.getvalue(), consent=True)
    assert op.run(fake_ctx, d)["data"]["p95"] == 220
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, consent=False))
