from .v400 import spec, field, require, number, report, source
from .. import media
from .v402 import line
import json

SPEC = spec(
    "词首动作合成",
    "在原片的讲解图区域描边。先标定本版词首锚点，运行后核对触发帧。",
    *[
        field(k, t, n, "number", min=a, max=b, step=1)
        for k, t, n, a, b in [
            ("x", "左缘像素", 618, 590, 1210),
            ("y", "上缘像素", 158, 122, 540),
            ("w", "宽度", 150, 10, 630),
            ("h", "高度", 100, 10, 424),
        ]
    ],
)


def render(ctx, filters, name):
    r = report(ctx)
    require(r["frames"] <= 14400, "合成仅接受 10 分钟以内的影片")
    out = ctx.out / name
    media._run(
        media.FF
        + [
            "-i",
            str(source(ctx)),
            "-map",
            "0:v",
            "-map",
            "0:a?",
            "-vf",
            filters,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            "3",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(out),
        ],
        timeout=300,
    )
    streams = json.loads(
        media._run(["ffprobe", "-v", "error", "-of", "json", "-show_streams", str(out)])
    )["streams"]
    v = next(x for x in streams if x["codec_type"] == "video")
    require(
        int(v["nb_frames"]) == r["frames"]
        and v["avg_frame_rate"] == "24/1"
        and any(x["codec_type"] == "audio" for x in streams) == r["audio"],
        "合成帧数或轨道不匹配",
    )
    return out


def paint(a, d):
    x, y, w, h = [
        number(d[k], low, high)
        for k, low, high in [
            ("x", 590, 1210),
            ("y", 122, 540),
            ("w", 10, 630),
            ("h", 10, 424),
        ]
    ]
    require(x + w <= 1220 and y + h <= 546, "标注越出图示区")
    return f"drawbox=x={x}:y={y}:w={w}:h={h}:color=0xFFAC6A@0.96:t=4:enable='between(n,{a['start']},{a['end'] - 1})'"


def run(ctx, d):
    p = ctx.latest("v406")
    require(p, "请先设置术语锚点")
    a = p["data"]
    require(a["key"] == line(ctx, a["id"])["key"], "原句已变，请重新标注")
    out = render(ctx, paint(a, d), "highlight.mp4")
    media._run(
        media.FF
        + [
            "-i",
            str(out),
            "-vf",
            f"select='eq(n,{a['start']})'",
            "-frames:v",
            "1",
            str(ctx.out / "onset.png"),
        ]
    )
    return dict(
        summary=f"已合成 · {a['term']} · F{a['start']}",
        data=a,
        warnings=["仅检查固定图文区域，不判定图中语义与词义是否对应。"],
    )
