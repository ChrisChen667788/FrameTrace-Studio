import pytest
from frametrace.studio_ops import n087 as op
from frametrace.production import defaults
import subprocess, io
from PIL import Image


def test_rgb(fake_ctx):
    def part(color):
        path = fake_ctx.root / (color + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=" + color + ":s=128x64:d=1:r=6",
                "-c:v",
                "libx264",
                str(path),
            ],
            check=True,
        )
        return path.read_bytes()

    mask = Image.new("L", (128, 64))
    mask.paste(255, (0, 0, 64, 64))
    buf = io.BytesIO()
    mask.save(buf, format="PNG")
    d = dict(
        defaults(op.SPEC),
        source=part("green"),
        candidate=part("blue"),
        mask=buf.getvalue(),
        review="QC",
    )
    assert op.run(fake_ctx, d)["data"]["changed"] == 4
    assert (fake_ctx.out / "original.mp4").read_bytes() == d["source"]
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, candidate=d["source"]))
