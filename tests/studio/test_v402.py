import pytest
from frametrace.studio_ops import v402 as m
from frametrace.projects import sample
import hashlib, json


def audio_context(ctx):
    ctx.project = sample("heat")
    ctx.report = dict(
        fps=24,
        frames=288,
        sha256="abc",
        shots=[dict(start_frame=i * 72, end_frame=(i + 1) * 72) for i in range(4)],
    )
    raw = "\n".join(
        f"{i + 1}\n{m.media._clock(i * 72 + 5)} --> {m.media._clock(i * 72 + 60)}\n句子\n"
        for i in range(4)
    )
    (ctx.root / "captions.srt").write_text(raw)
    (ctx.root / "sha256.json").write_text(
        json.dumps({"captions.srt": hashlib.sha256(raw.encode()).hexdigest()})
    )
    return ctx


def test_sheet(fake_ctx):
    c = audio_context(fake_ctx)
    rows = m.run(c, {})["data"]["cues"]
    assert rows[1]["id"] == "S02-01" and rows[1]["first_sample"] == 77 * 2000
    c.v += 1
    assert m.line(c, "S02-01")["key"] != rows[1]["key"]
    with pytest.raises(ValueError):
        m.line(c, "S88-01")
