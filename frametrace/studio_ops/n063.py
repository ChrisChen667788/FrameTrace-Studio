from .n062 import *

SPEC = spec(
    "合版与原片回退",
    "无损拼接视频段，移动字幕与精确 PCM 样点。可选择仅导出未改动的原片副本。",
    option("mode", "交付内容", "剪辑版", "原版回退"),
    kind="film",
)


def clock(frame):
    ms = round(frame * 1000 / 24)
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def tracks(nodes, lines, pcm):
    out = []
    srt = []
    for n in nodes:
        a = n["source"]
        b = a + n["frames"]
        k = n["start"] - a
        buf = pcm[a * 4000 : b * 4000]
        need(len(buf) == n["frames"] * 4000, "母带截断")
        out.append(buf)
        for l in lines:
            if a <= l["start"] < l["end"] <= b:
                srt.append(
                    f"{len(srt) + 1}\n{clock(l['start'] + k)} --> {clock(l['end'] + k)}\n{l['label']}\n\n"
                )
    return b"".join(out), "".join(srt)


def inputs(ctx, doc):
    p, _ = audio_path(ctx, doc["settings"]["audio"])
    with wave.open(str(p)) as f:
        need(
            (f.getnchannels(), f.getframerate(), f.getsampwidth()) == (1, 48000, 2)
            and f.getnframes() <= 48000 * 1800,
            "仅支持 30 分钟以内标准音轨",
        )
        return tracks(doc["nodes"], manifest(ctx), f.readframes(f.getnframes()))


def run(ctx, d):
    out = ctx.out / "cut.mp4"
    if d["mode"] == "原版回退":
        shutil.copyfile(source(ctx), out)
        return result("原片已完整复制", original=True, sha256=digest(out))
    doc = active_plan(ctx)
    job = latest(ctx, "n062")
    need(job["plan"] == fingerprint(doc) and not job["pending"], "请完成本次断点续算")
    pcm, srt = inputs(ctx, doc)
    save(ctx.out / "audio.wav", pcm)
    (ctx.out / "cut.srt").write_text(srt)
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        folder = Path(t)
        index = folder / "parts.txt"
        rows = []
        for i, n in enumerate(doc["nodes"]):
            key = n["signature"]
            p = ctx.file("n062", key + ".mp4")
            need(job["cache"][key] == digest(p), "缓存失效")
            name = f"{i}.mp4"
            shutil.copyfile(p, folder / name)
            rows.append("file " + name)
        index.write_text("\n".join(rows))
        ff(
            "-f",
            "concat",
            "-safe",
            1,
            "-i",
            index,
            "-i",
            ctx.out / "audio.wav",
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            out,
        )
    verify(out, doc["frames"], doc["width"])
    return result(
        f"{doc['frames']} 帧已合版",
        original=False,
        plan=fingerprint(doc),
        sha256=digest(out),
        until=doc["until"],
    )
