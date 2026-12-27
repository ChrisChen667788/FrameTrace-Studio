from frametrace.studio_ops import v514 as m
import pytest


def test_window_receipt(fake_ctx):
    d = dict(surface="window", consent=True, reason="失焦", ms=64)
    r = m.run(fake_ctx, dict(events=[d]))
    assert not r["data"]["retained_pixels"] and not list(fake_ctx.out.iterdir())
    for p in [
        dict(surface="monitor"),
        dict(consent=False),
        dict(title="private"),
        dict(image="blob:"),
        dict(reason="进行中"),
    ]:
        with pytest.raises(ValueError):
            m.run(fake_ctx, dict(events=[dict(d, **p)]))
