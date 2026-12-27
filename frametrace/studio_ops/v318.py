import io
import zipfile

from PIL import Image, ImageDraw

from ..media import _font
from .v300 import choice, digest, dump, features, get, spec, val
from .v315 import edge
from .v317 import DEFAULT

SPEC = spec(
    "词帧与目标联动",
    "按 24 fps 人工锁定词窗。start 含、end 不含。0 为中心孔，1 起为安装孔。轨道或母版变化后需重制。",
    choice("width", "画幅宽度", "960", "1280", "1920"),
    dict(
        key="cues",
        label="逐词标记列表",
        type="json",
        default=[
            dict(start=8, end=37, k=1, word="安装孔 01"),
            dict(start=43, end=78, k=0, word="中心孔"),
        ],
    ),
)


def current(ctx):
    return (ctx.latest("v317") or {}).get("data", {}).get("style", DEFAULT)


def validate(cues, p, frames):
    if not isinstance(cues, list) or not 1 <= len(cues) <= 64:
        raise ValueError("输入 1 至 64 个词窗")
    end = 0
    by_frame = {}
    for c in cues:
        if not isinstance(c, dict) or set(c) != {"start", "end", "k", "word"}:
            raise ValueError("请提供 start、end、k、word")
        start = val(c["start"], end, len(frames) - 1, True)
        end = val(c["end"], start + 2, len(frames), True)
        k = val(c["k"], 0, len(features(p)[3]), True)
        if (
            not isinstance(c["word"], str)
            or not 1 <= len(c["word"].strip()) <= 18
            or any(ord(s) < 32 for s in c["word"])
        ):
            raise ValueError("词标限 1 至 18 个可见字符")
        for n in range(start, end):
            by_frame[n] = c | dict(k=k)
    return by_frame


def layer(p, f, c, style, width):
    w = width * 2
    h = w * 9 // 16
    scale = w / 1920
    margin = round(w * style["margin"] / 100)
    points = edge(p, f, c["k"], w, h)
    xs, ys = zip(*points)
    if min(xs) < 4 or max(xs) > w - 4 or min(ys) < 4 or max(ys) > h - 4:
        raise ValueError(f"第 {f['frame']} 帧指向特征越界")
    font = _font(round(style["size"] * scale), True)
    tw = round(font.getlength(c["word"]) + 48 * scale)
    th = round((style["size"] + 30) * scale)
    # Keep a stable leader side throughout the cue, nearest the feature.
    right = c["right"]
    y = round((max(ys) + min(ys)) / 2)
    start = (
        max(points, key=lambda xy: xy[0])
        if right
        else min(points, key=lambda xy: xy[0])
    )
    tx = w - margin - tw if right else margin
    ty = min(h - th - margin, max(margin, y - th // 2))
    if (right and tx < max(xs) + 36 * scale) or (
        not right and tx + tw > min(xs) - 36 * scale
    ):
        raise ValueError(
            f"第 {f['frame']} 帧标签与被指特征冲突，请缩短词标、调低字号或后退"
        )
    im = Image.new("RGBA", (w, h))
    pen = ImageDraw.Draw(im)
    fill = style["accent"]
    for color, lw in [(style["base"], 9), (fill, 4)]:
        pen.line(points, fill=color, width=max(2, round(lw * scale)), joint="curve")
        pen.line(
            [start, (tx if right else tx + tw, ty + th // 2)],
            fill=color,
            width=max(1, round((lw - 1) * scale)),
        )
    r = round(8 * scale)
    x, y = start
    pen.ellipse((x - r, y - r, x + r, y + r), fill=fill, outline=style["base"], width=2)
    pen.rounded_rectangle(
        (tx, ty, tx + tw, ty + th),
        radius=round(10 * scale),
        fill=style["base"],
        outline=fill,
        width=max(1, round(2 * scale)),
    )
    pen.text(
        (tx + tw // 2, ty + th // 2),
        c["word"],
        font=font,
        anchor="mm",
        fill=style["ink"],
    )
    return im.resize((width, h // 2), Image.Resampling.LANCZOS)


def run(ctx, d):
    if d["width"] not in {"960", "1280", "1920"}:
        raise ValueError("画幅不支持")
    width = int(d["width"])
    frames = get(ctx)["track"]
    active = validate(d["cues"], ctx.project.params, frames)
    style = current(ctx)
    for c in d["cues"]:
        first = c["start"]
        coords = edge(ctx.project.params, frames[first], c["k"], width, width * 9 // 16)
        right = c["k"] == 0 or sum(pt[0] for pt in coords) >= width * len(coords) / 2
        for i in range(first, c["end"]):
            active[i]["right"] = right
    data = dict(width=width, cues=d["cues"], track=frames, style=style)
    dump(ctx.out, "cue.json", data)
    blank = Image.new("RGBA", (width, width * 9 // 16))
    empty = io.BytesIO()
    blank.save(empty, "PNG")
    with zipfile.ZipFile(ctx.out / "layers.zip", "w") as z:
        for i, f in enumerate(frames):
            if i in active:
                overlay = layer(ctx.project.params, f, active[i], style, width)
                if i == min(active):
                    overlay.save(ctx.out / "indicator.png")
                buf = io.BytesIO()
                overlay.save(buf, "PNG")
                raw = buf.getvalue()
            else:
                raw = empty.getvalue()
            z.writestr(f"cue_{i:04d}.png", raw)
    data["layers_sha256"] = digest((ctx.out / "layers.zip").read_bytes())
    return dict(
        summary=f"{len(d['cues'])} 个词窗 · {len(active)} 帧标记 · {len(frames)} 帧透明图层",
        data=data,
        rows=d["cues"],
    )
