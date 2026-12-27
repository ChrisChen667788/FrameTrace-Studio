from .n063 import *

SPEC = spec(
    "冷构建逐帧复核",
    "从原片重新渲染。按帧比较像素摘要，另核对无损旁白和字幕，报告第一个差异。",
    kind="film",
)


def frames(path):
    return [
        r.rsplit(",", 1)[-1].strip()
        for r in ff(
            "-i", path, "-map", "0:v:0", "-pix_fmt", "yuv420p", "-f", "framehash", "-"
        )
        .decode()
        .splitlines()
        if r and r[0] != "#"
    ]


def equal(a, b):
    need(len(a) == len(b) > 0, "帧数有差异")
    for i, (x, y) in enumerate(zip(a, b)):
        need(x == y, f"像素不同，首个差异帧 {i}")


def run(ctx, d):
    doc = active_plan(ctx)
    cut = latest(ctx, "n063")
    need(not cut["original"] and cut["plan"] == fingerprint(doc), "请先合成当前剪辑版")
    src = source(ctx)
    cold = []
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        p = Path(t) / "cold.mp4"
        for node in doc["nodes"]:
            render(src, node, p, doc["width"])
            cold.extend(frames(p))
    equal(cold, frames(ctx.file("n063", "cut.mp4")))
    pcm, srt = inputs(ctx, doc)
    with wave.open(str(ctx.file("n063", "audio.wav"))) as f:
        need(f.readframes(f.getnframes()) == pcm, "PCM 有差异")
    need(ctx.file("n063", "cut.srt").read_text() == srt, "字幕有差异")
    dump(
        ctx,
        "comparison.json",
        dict(
            frames=cold, pcm=hashlib.sha256(pcm).hexdigest(), subtitles=fingerprint(srt)
        ),
    )
    return result(
        f"{len(cold)} 帧 · PCM · 字幕一致", verified=cut["sha256"], until=doc["until"]
    )
