from .n058 import *

SPEC = spec(
    "三句局部定剪",
    "保留原母带。逐句留白补齐，校验变更区间以外的每一个样点。授权、术语或片源不符则拒收。",
    toggle("review", "已逐句听审术语及数字"),
    kind="film",
)


def splice(original, lines, takes):
    lookup = {r["id"]: r for r in lines}
    output = original
    last = 0
    for meta, pcm in takes:
        row = lookup.get(meta["id"])
        need(
            row and row["start"] * 4000 >= last and row["end"] * 4000 <= len(original),
            "录音窗重叠或超限",
        )
        output = replace(output, row, pcm, meta)
        need(
            output[last : row["start"] * 4000] == original[last : row["start"] * 4000],
            "非目标区发生变化",
        )
        last = row["end"] * 4000
    need(
        last and len(output) == len(original) and output[last:] == original[last:],
        "片尾发生变化",
    )
    return output


def run(ctx, d):
    batch = latest(ctx, "n058")
    need(
        batch["ready"]
        and d["review"] is True
        and latest(ctx, "n057")["sha256"] == batch["sheet"],
        "须按最新校音单复核后再定剪，超窗录音请补录",
    )
    data = [
        (m, raw(ctx.file("n058", m["id"] + ".wav").read_bytes()))
        for m in batch["takes"]
    ]
    pcm = splice(master(ctx), manifest(ctx), data)
    p = ctx.out / "mix.wav"
    save(p, pcm)
    remux(ctx, p, "review.mp4")
    return result(
        f"{len(data)} 句已定剪 · 原母带保留",
        [],
        ["仅限授权范围内审"],
        sha256=digest(p),
        batch=fingerprint(batch),
        until=batch["until"],
        sheet=batch["sheet"],
    )
