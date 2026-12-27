import pytest
from frametrace.studio_ops import v400 as m
from frametrace.projects import sample


def test_rundown(fake_ctx):
    fake_ctx.project = sample("heat")
    d = dict(goal="条件？", roles={"S02": "核对"}, audience="工程师")
    out = m.run(fake_ctx, d)
    assert (
        out["rows"][1]["任务"] == "核对"
        and "送读" in (fake_ctx.out / "lesson.md").read_text()
    )
    with pytest.raises(ValueError):
        m.run(fake_ctx, {**d, "roles": {"S88": "错误"}})
