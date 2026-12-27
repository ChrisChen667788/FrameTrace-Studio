import pytest
from frametrace.studio_ops.n047 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n047(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    from frametrace.studio_ops import n045

    r = n045.run(c, defaults(n045.SPEC) | dict(brief="一段话。转折。"))
    c.latest = lambda k: r if k == "n045" else None
    run(c, d)
    assert "转折" in (c.out / "script.md").read_text() and ET.parse(
        c.out / "tracks.svg"
    ).getroot().tag.endswith("svg")
    with pytest.raises(ValueError):
        run(c, d | dict(width=0))
