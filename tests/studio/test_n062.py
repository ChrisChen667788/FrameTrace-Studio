import pytest
from frametrace.studio_ops.n062 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n062(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    p = c.out / "src.mp4"
    ff("-f", "lavfi", "-i", "color=blue:s=320x180:r=24", "-frames:v", 8, p)
    node = dict(source=1, frames=6, fadeIn=1, fadeOut=1, brightness=0.01)
    render(p, node, c.out / "ok.mp4", 320)
    with pytest.raises(ValueError):
        render(p, node | {"frames": 9}, c.out / "bad.mp4", 320)
