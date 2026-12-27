import pytest
from frametrace.studio_ops import n084 as op
from frametrace.production import defaults
import hashlib, subprocess
from frametrace.studio_ops import n083


def test_cost(dbctx):
    d = defaults(n083.SPEC)
    path = dbctx.root / "test.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=160x96:d=1",
            "-c:v",
            "libx264",
            str(path),
        ],
        check=True,
    )
    b = path.read_bytes()
    a = dict(
        defaults(op.SPEC),
        movie=b,
        sha=hashlib.sha256(b).hexdigest(),
        seconds=1,
        minimum=160,
        audio=False,
        sign="A",
    )
    n083.run(dbctx, d)
    with pytest.raises(ValueError):
        op.run(dbctx, a)
    n083.run(dbctx, dict(d, action="实付", receipt="R"))
    assert op.run(dbctx, a)["data"]["per_minute"] == 18000
    with pytest.raises(ValueError):
        op.run(dbctx, dict(a, audio=True))
