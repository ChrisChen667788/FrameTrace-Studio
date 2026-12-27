from .v400 import spec, field, require, number, report
from .v407 import render

SPEC = spec(
    "切点柔和过渡",
    "在切点两侧短暂淡入淡出，复制原音轨。可选择深灰或纸白，避免误认黑场。",
    field("cut", "在第几镜后过渡", 1, "number", min=1, max=23, step=1),
    field("width", "单侧帧数", 5, "number", min=2, max=24, step=1),
    field("color", "过渡底色", "深灰", "select", options=["深灰", "纸白"]),
)


def edges(r, cut, width):
    i = number(cut, 1, len(r["shots"]) - 1)
    n = number(width, 2, 24)
    a, b = r["shots"][i - 1 : i + 1]
    require(
        min(a["frames"], b["frames"]) >= 2 * n and a["end_frame"] == b["start_frame"],
        "过渡区间不足",
    )
    p = a["end_frame"]
    return p - n, p, p + n


def run(ctx, d):
    a, p, b = edges(report(ctx), d["cut"], d["width"])
    color = {"深灰": "0x22313A", "纸白": "0xF6F4ED"}.get(d["color"])
    require(color, "底色无效")
    # Only touch the transition window. Avoid a per-pixel expression
    # over the entire film, especially on long instructional pieces.
    f = ",".join(
        f"drawbox=w=iw:h=ih:t=fill:color={color}@{1 - abs(i - p) / (p - a):.8f}:enable='eq(n,{i})'"
        for i in range(a + 1, b)
    )
    render(ctx, f, "transition.mp4")
    return dict(
        summary=f"F{p} · 双侧 {p - a} 帧过渡",
        data={"range": [a, b + 1], "cut": p},
        warnings=["已烧录的字幕也会随画面淡化，请检查切点。"],
    )
