from .n068 import *
from . import v416, v417, v418

SPEC = spec(
    "长片章节与独立插播",
    "指定连续镜号，导出可独立播放的讲解片、字幕及主附片时间映射。主片时钟保持独立。",
    num("first", "首镜序号", 1, 1, 24, step=1),
    num("last", "末镜序号", 1, 1, 24, step=1),
    num("at", "在主片第几帧前插入", 135, 1, 86399, step=1),
    kind="film",
)


def mapping(shots, d):
    i = whole(d["first"], 1, len(shots))
    j = whole(d["last"], i, len(shots))
    a = shots[i - 1]["start_frame"]
    b = shots[j - 1]["end_frame"]
    n = shots[-1]["end_frame"]
    k = whole(d["at"], 1, n - 1)
    return dict(
        source=a,
        length=b - a,
        at=k,
        frames=n,
        segments=[
            ["main", 0, k, 0],
            ["insert", k, k + b - a, 0],
            ["main", k + b - a, n + b - a, k],
        ],
        combined=n + b - a,
    )


def run(ctx, d):
    p = source(ctx)
    s = report(ctx)["shots"]
    doc = mapping(s, d)
    a, n, k = doc["source"], doc["length"], doc["at"]
    lines = manifest(ctx)
    need(
        not any(l["start"] < k < l["end"] for l in lines),
        "插播会打断主讲，请调整至句间",
    )
    cap = [l for l in lines if a <= l["start"] < l["end"] <= a + n]
    body = "".join(
        f"{i}\n{clock(l['start'] - a)} --> {clock(l['end'] - a)}\n{l['label']}\n\n"
        for i, l in enumerate(cap, 1)
    )
    (ctx.out / "extra.srt").write_text(body)
    extra = ctx.out / "extra.mp4"
    ff(
        "-ss",
        f"{a / 24:.9f}",
        "-i",
        p,
        "-t",
        f"{n / 24:.9f}",
        "-c:v",
        "libx264",
        "-threads",
        3,
        "-crf",
        16,
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        extra,
    )
    verify(extra, n, ctx.report["width"])
    doc.update(
        sha256=digest(extra),
        main=digest(p),
        chapters=[
            [s["start_frame"], q.title]
            for s, q in zip(s, ctx.project.shots, strict=True)
        ],
    )
    dump(ctx, "map.json", doc)
    return result(f"{n} 帧独立讲解 · 主片第 {k} 帧前回看", **doc)
