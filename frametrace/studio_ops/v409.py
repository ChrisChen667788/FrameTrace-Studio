from .v400 import spec, field, require, number, clean, source, dump
from .. import media
from PIL import Image, ImageDraw
import re

SPEC = spec(
    "课程视觉签条",
    "在右上角预览本团队签条，并获得透明 PNG。替换前人工复查原画面字标。",
    field("label", "团队代号", "技术复核"),
    field("rev", "规范版次", 1, "number", min=1, max=999, step=1),
    field("fg", "文字色", "#082E2A"),
    field("bg", "底色", "#8CE4CF"),
)


def lum(color):
    require(
        isinstance(color, str) and re.fullmatch("#[0-9A-Fa-f]{6}", color),
        "请使用 #RRGGBB",
    )
    return sum(
        f * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
        for f, x in zip(
            [0.2126, 0.7152, 0.0722], [a / 255 for a in bytes.fromhex(color[1:])]
        )
    )


def patch(d):
    a, b = lum(d["fg"]), lum(d["bg"])
    require((max(a, b) + 0.05) / (min(a, b) + 0.05) >= 4.5, "对比不足，请换色")
    text = clean(d["label"], 16)
    require(media._font(20, True).getlength(text) <= 170, "签条文字过宽")
    img = Image.new("RGBA", (1280, 720))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((1020, 28, 1220, 72), radius=6, fill=d["bg"])
    media._text(draw, 1120, 50, text, d["fg"], 20, True, "mm")
    return img


def run(ctx, d):
    rev = number(d["rev"], 1, 999)
    img = patch(d)
    img.save(ctx.out / "brand.png")
    with Image.open(source(ctx, "poster.jpg")) as poster:
        Image.alpha_composite(poster.convert("RGBA"), img).convert("RGB").save(
            ctx.out / "proof.jpg", quality=96
        )
    key = media._key(d)
    dump(ctx, "template.json", dict(fields=d, key=key))
    return dict(
        summary=f"{d['label']} · 规范 {rev} · {key[:10]}", data=dict(key=key, spec=d)
    )
