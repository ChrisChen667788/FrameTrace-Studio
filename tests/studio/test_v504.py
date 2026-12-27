import pytest
from frametrace.studio_ops import v504 as op
from frametrace.production import defaults


def test_v504(fake_ctx):
    ctx = fake_ctx
    d = defaults(op.SPEC)
    import subprocess, hashlib

    p = ctx.root / "in.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=160x96:r=24:d=1",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            "-y",
            str(p),
        ],
        check=True,
    )
    b = p.read_bytes()
    d.update(movie=b, sha=hashlib.sha256(b).hexdigest(), minimum=160, seconds=1)
    assert (
        op.run(ctx, d)["data"]["audio"] and (ctx.out / "delivery.mp4").read_bytes() == b
    )
    for wrong in (dict(d, minimum=1920), dict(d, seconds=3), dict(d, sha="0" * 64)):
        with pytest.raises(ValueError):
            op.run(ctx, wrong)
