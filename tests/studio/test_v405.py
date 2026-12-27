from frametrace.studio_ops import v405 as m
from .test_v402 import audio_context
from .test_v403 import pickup
from frametrace.studio_ops import v403


def test_batch(fake_ctx):
    c = audio_context(fake_ctx)
    x = v403.run(c, pickup(c))["data"]
    d = dict(actor="甲", mode="补丁", rows=[x])
    assert not m.run(c, d)["data"]["blocked"]
    for patch in [dict(mode="全量"), dict(rows=[x, x]), dict(actor="乙")]:
        assert m.run(c, {**d, **patch})["data"]["blocked"]
