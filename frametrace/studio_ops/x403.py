"""Rebuild in an isolated directory and compare decoded media without promoting it."""

from .n064 import frames, equal
from .x401 import *
from . import x401

SPEC = spec(
    "曲线合成逐帧冷验",
    "对上一次曲线合成强制禁用缓存，在独立目录重建。逐帧核对解码画面，逐字节核对 WAV、SRT。",
    kind="film",
)


def run(ctx, d):
    row = ctx.last("x401")
    need(row, "先进行曲线合成")
    data = row["result"]["data"]
    with tempfile.TemporaryDirectory(dir=ctx.out) as folder:
        c = copy.copy(ctx)
        c.out = Path(folder)
        x401.run(c, row["inputs"] | dict(timeline=data["timeline"], cold=True))
        hashes = frames(ctx.file("x401", "program.mp4"))
        equal(hashes, frames(c.out / "program.mp4"))
        for name in ("program.wav", "program.srt"):
            need(
                digest(ctx.file("x401", name)) == digest(c.out / name),
                name + " 核查不符",
            )
    dump(ctx, "decoded.json", hashes)
    return result(
        f"{len(hashes)} 帧一致 · 48 kHz 母带及字幕一致",
        source=row["rid"],
        frames=len(hashes),
        until=data["until"],
        timeline=data["timeline"],
    )
