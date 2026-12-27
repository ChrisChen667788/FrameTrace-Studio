import pytest
from frametrace.studio_ops import v403 as m
from .test_v402 import audio_context
from datetime import date


def pickup(c):
    p = c.out / "demo.wav"
    m.save(p, b"\x20\x01" * 48000)
    return dict(
        id="S01-01",
        actor="甲",
        until=date.today().isoformat(),
        ok=True,
        wav=p.read_bytes(),
    )


def test_pickup(fake_ctx):
    c = audio_context(fake_ctx)
    d = pickup(c)
    assert m.run(c, d)["data"]["samples"] == 48000
    for patch in [dict(ok=False), dict(until="2000-01-01"), dict(wav=b"bad")]:
        with pytest.raises(ValueError):
            m.run(c, {**d, **patch})
