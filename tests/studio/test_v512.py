import io, wave, pytest
from frametrace.studio_ops import v512 as m


def wav(samples):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as f:
        f.setparams((1, 2, 48000, len(samples) // 2, "NONE", "NONE"))
        f.writeframes(samples)
    return buf.getvalue()


def test_capture(fake_ctx):
    d = dict(audio=wav(b"\x00\x40\x00\xc0" * 12000), consent=True)
    a = m.run(fake_ctx, d)["data"]
    assert (
        a["seconds"] == 0.5
        and abs(a["peak"] + 6.02) < 0.01
        and (fake_ctx.out / "recording.wav").exists()
    )
    for p in [
        dict(consent=False),
        dict(audio=wav(bytes(24000))),
        dict(audio=b"not audio"),
    ]:
        with pytest.raises(ValueError):
            m.run(fake_ctx, {**d, **p})
    assert not (fake_ctx.out / "review-in").exists()
