from .v400 import spec, field, require, number, report, source
from .. import media
from .v402 import cues

SPEC = spec(
    "字幕定剪校时",
    "两个偏移量以影片首尾为基准，逐帧线性插值。只改侧挂字幕，不修改已烧录画面。",
    field("start", "片头偏移帧", 0, "number", min=-120, max=120, step=1),
    field("end", "片尾偏移帧", 0, "number", min=-120, max=120, step=1),
)


def adjust(items, total, first, last):
    def f(x):
        return x + round(first + (last - first) * x / total)

    out = []
    for a, b, t in items:
        left, right = f(a), f(b)
        require(
            0 <= left < right <= total and (not out or out[-1][1] <= left),
            "校时导致越界、重叠或空窗，请缩小偏移量",
        )
        out.append((left, right, t))
    return out


def run(ctx, d):
    total = report(ctx)["frames"]
    before = cues(source(ctx, "captions.srt").read_text(encoding="utf8"), total)
    items = adjust(
        before, total, number(d["start"], -120, 120), number(d["end"], -120, 120)
    )
    srt = "".join(
        f"{i}\n{media._clock(a)} --> {media._clock(b)}\n{t}\n\n"
        for i, (a, b, t) in enumerate(items, 1)
    )
    (ctx.out / "aligned.srt").write_text(srt, encoding="utf8")
    (ctx.out / "aligned.vtt").write_text(media.captions_vtt(srt), encoding="utf8")
    issues = media._readability("review", items, 0)
    return dict(
        summary=f"共 {len(items)} 条字幕 · {len(issues)} 处可读性提示",
        rows=[
            {"原起帧": src[0], "校正起帧": a, "校正出帧": b, "字幕": label}
            for src, (a, b, label) in zip(before, items)
        ][:200],
        data=dict(issues=issues),
    )
