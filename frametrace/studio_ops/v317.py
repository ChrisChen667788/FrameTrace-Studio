import json
import re

from PIL import Image, ImageDraw

from ..media import _font
from .v300 import digest, dump, file, number, spec, val

DEFAULT = dict(base="#101923", ink="#E4F1F5", accent="#60E5C7", size=32, margin=5)
SPEC = spec(
    "可迁移视觉母版",
    "设定目标联动标签样式。导入时以文件为准，不载入项目名称或外部字体。保存后需重制指示器。",
    file("preset", "母版 JSON（可选）", ".json", False),
    *(
        dict(key=k, label=label, default=DEFAULT[k], type="text")
        for k, label in zip(["base", "ink", "accent"], ["底色", "文字色", "指示色"])
    ),
    number("size", "1080p 字号 px", 32, 20, 68, True),
    number("margin", "保护边界 %", 5, 2, 15),
)


def luminance(s):
    if not isinstance(s, str) or not re.fullmatch(r"#[0-9A-Fa-f]{6}", s):
        raise ValueError("请用 #RRGGBB 色值")

    def light(c):
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return sum(
        weight * light(int(s[i : i + 2], 16) / 255)
        for i, weight in zip([1, 3, 5], [0.2126, 0.7152, 0.0722])
    )


def run(ctx, d):
    if d["preset"]:
        source = json.loads(d["preset"])
        if (
            not isinstance(source, dict)
            or source.get("format") != "ft-style/1"
            or not isinstance(source.get("style"), dict)
            or set(source["style"]) != set(DEFAULT)
        ):
            raise ValueError("母版格式不符")
        style = source["style"]
    else:
        style = {k: d[k] for k in DEFAULT}
    base = luminance(style["base"])

    def contrast(k):
        l = luminance(style[k])
        return (max(base, l) + 0.05) / (min(base, l) + 0.05)

    if contrast("ink") < 4.5 or contrast("accent") < 3:
        raise ValueError("正文对比须达 4.5，标记须达 3")
    val(style["size"], 20, 68, True)
    val(style["margin"], 2, 15)
    prev = (ctx.latest("v317") or {}).get("data", {}).get("style", DEFAULT)
    rows = [
        {"字段": k, "旧值": prev[k], "新值": style[k]}
        for k in DEFAULT
        if style[k] != prev[k]
    ]
    payload = dict(format="ft-style/1", style=style)
    dump(ctx.out, "style.json", payload)
    im = Image.new("RGB", (960, 200), style["base"])
    pen = ImageDraw.Draw(im)
    pen.rounded_rectangle((46, 62, 57, 138), radius=4, fill=style["accent"])
    pen.text(
        (80, 100),
        "01    ·    观察中心孔",
        font=_font(int(style["size"])),
        anchor="lm",
        fill=style["ink"],
    )
    im.save(ctx.out / "reference.png")
    capacity = int((1920 - 2 * 1920 * style["margin"] / 100) / style["size"])
    return dict(
        summary=f"正文对比 {contrast('ink'):.1f} · 1080p 每行约 {capacity} 个全角字",
        rows=rows,
        warnings=["请重算版式与特征遮挡"] if rows else [],
        data=payload | dict(sha=digest((ctx.out / "style.json").read_bytes())),
    )
