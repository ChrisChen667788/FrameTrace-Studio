from .v400 import spec, field, require, number, report, source, dump
from .. import media

SPEC = spec(
    "逐帧暗场检查",
    "全帧解码，按 64 × 36 亮度缩图发现近黑区间。不能替代语义遮挡审查。",
    field(
        "scope", "检测区", "全画面", "select", options=["全画面", "图示区", "字幕区"]
    ),
    field("limit", "近黑峰值门槛", 32, "number", min=1, max=128, step=1),
)


def dark(raw, n, limit):
    size = 64 * 36
    require(n > 0 and len(raw) == size * n, "帧数据不完整")
    threshold = number(limit, 1, 128)
    spans = []
    for i in range(n):
        if max(raw[i * size : (i + 1) * size]) >= threshold:
            continue
        if spans and i == spans[-1][1]:
            spans[-1][1] += 1
        else:
            spans.append([i, i + 1])
    return spans


def run(ctx, d):
    r = report(ctx)
    n = number(r["frames"], 1, 14400)
    region = {
        "全画面": "1280:720:0:0",
        "图示区": "630:424:590:122",
        "字幕区": "1160:110:60:566",
    }.get(d["scope"])
    require(region, "检测区域无效")
    raw = media._run(
        media.FF
        + [
            "-xerror",
            "-i",
            str(source(ctx)),
            "-an",
            "-vf",
            f"crop={region},scale=64:36,format=gray",
            "-fps_mode",
            "passthrough",
            "-frames:v",
            str(n + 1),
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=300,
    )
    spans = dark(raw, n, d["limit"])
    data = dict(frames=n, spans=spans, scope=d["scope"], limit=d["limit"])
    dump(ctx, "dark.json", data)
    return dict(
        summary=f"{n} 帧 · {len(spans)} 段近黑",
        data=data,
        rows=[{"起帧": a, "末帧": b - 1, "长度帧": b - a} for a, b in spans[:200]],
        warnings=["有近黑区间，留白、淡出和内嵌暗图须逐段复核。"] if spans else [],
    )
