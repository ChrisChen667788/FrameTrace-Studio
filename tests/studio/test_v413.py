import pytest
from frametrace.studio_ops import v413 as m


def test_cost(fake_ctx):
    fake_ctx.report = dict(
        frames=48,
        fps=24,
        audio=True,
        shots=[
            dict(frames=24, id="S01", picture_cached=True, audio_cached=False),
            dict(frames=24, id="S02", picture_cached=False, audio_cached=False),
        ],
    )
    d = dict(visual=2, sound=1, width=6)
    a = m.run(fake_ctx, d)["data"]
    assert a == dict(cold=7, estimated=5, saved=2)
    with pytest.raises(ValueError):
        m.run(fake_ctx, dict(d, visual=float("inf")))
