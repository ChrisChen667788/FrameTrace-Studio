from frametrace.studio_ops import v513 as m
import pytest


def test_cancel_stats(fake_ctx):
    e = [dict(seq=i, cause="手动", ms=i / 2) for i in range(1, 21)]
    d = m.run(fake_ctx, dict(events=e))["data"]
    assert d["p95"] == 9.5 and d["p50"] == 5 and d["peak"] == 10
    for v in [[], e + [e[0]], [dict(seq=1, cause="声强", ms=-1)]]:
        with pytest.raises(ValueError):
            m.run(fake_ctx, dict(events=v))
