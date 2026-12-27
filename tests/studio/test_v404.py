import pytest
from frametrace.studio_ops import v404 as m
from .test_v402 import audio_context
from .test_v403 import pickup
from frametrace.studio_ops import v403


def test_replace(fake_ctx, monkeypatch):
    c = audio_context(fake_ctx)
    meta = v403.run(c, pickup(c))["data"]
    pcm = v403.raw((c.out / "take.wav").read_bytes())
    row = m.line(c, "S01-01")
    before = b"\x01" * 1200000
    result = m.replace(before, row, pcm, meta)
    assert (
        result[:20000] == before[:20000]
        and result[20000:116000] == pcm
        and result[240000:] == before[240000:]
    )
    with pytest.raises(ValueError):
        m.replace(before, {**row, "end": 10}, pcm, meta)
    with pytest.raises(ValueError):
        m.replace(before, {**row, "key": "stale"}, pcm, meta)
    with pytest.raises(ValueError):
        m.replace(before, row, pcm, {**meta, "until": "2000-01-01"})
    # Bind the derivative to the selected take, not the most recent license at download time.
    c.latest = lambda op: dict(data=meta)
    c.file = lambda op, name: c.out / name
    monkeypatch.setattr(m, "master", lambda ctx: before)
    monkeypatch.setattr(
        m, "remux", lambda ctx, path, name: (ctx.out / name).write_bytes(b"synthetic")
    )
    d = dict(id=row["id"], mode="采用补录", ok=True, take=meta["sha256"])
    adopted = m.run(c, d)["data"]
    assert (adopted["until"], adopted["take"]) == (meta["until"], meta["sha256"])
    restored = m.run(c, {**d, "mode": "恢复原音"})["data"]
    assert restored["until"] is None and restored["take"] is None
