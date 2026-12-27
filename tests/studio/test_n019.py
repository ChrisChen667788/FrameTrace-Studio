import pytest
from frametrace.studio_ops.n019 import *


def test_n019(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    b = subprocess.check_output(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x64:rate=8",
            "-t",
            "0.5",
            "-f",
            "mp4",
            "-movflags",
            "frag_keyframe+empty_moov",
            "pipe:1",
        ]
    )
    d.update(video=b, video_name="q.mp4")
    assert run(c, d)["data"]["duration"] <= 0.6
    with pytest.raises(ValueError):
        run(c, d | dict(start=2))
