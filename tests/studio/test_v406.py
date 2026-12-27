import pytest
from frametrace.studio_ops import v406 as m
from .test_v402 import audio_context


def test_anchor(fake_ctx):
    c = audio_context(fake_ctx)
    d = dict(id="S01-01", term="两股", nth=1, offset=50, span=5)
    a = m.run(c, d)["data"]
    assert a["start"] == 6 and a["sample"] == 12400
    for p in [dict(offset=2300), dict(span=80), dict(nth=3)]:
        with pytest.raises(ValueError):
            m.run(c, {**d, **p})
