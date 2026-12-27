from ..production import *

from PIL import Image, ImageDraw
from .n017 import sha

SPEC = spec(
    "表盘量程标定与保护区",
    "从屏幕右向顺时针计角。按线性标尺派生产品、标注与微距图。折射偏移只作平板近似。",
    num("lo", "起点值", 0, -10000, 10000),
    num("hi", "终点值", 100, -10000, 10000),
    num("value", "实际指示值", 62, -10000, 10000, step=0.01),
    num("start", "零点 °", 135, -360, 360),
    num("span", "扫角 °", 270, 45, 340),
    num("ticks", "刻度总区间", 50, 10, 200, step=1),
    num("index", "折射率", 1.5, 1, 3, step=0.01),
    num("glass", "平板厚度 mm", 2, 0, 50),
    num("tilt", "入射角 °", 15, 0, 75),
)


def dial(d, mode, angle):
    size = 900 if mode == "macro" else 640
    cx = cy = size // 2
    r = size * 0.46 if mode != "product" else size * 0.37
    im = Image.new("RGB", (size, size), "#111a24")
    pen = ImageDraw.Draw(im)

    def xy(rad, a):
        b = math.radians(a)
        return cx + rad * r * math.cos(b), cy + rad * r * math.sin(b)

    def circle(rad, fill):
        q = r * rad
        pen.ellipse((cx - q, cy - q, cx + q, cy + q), fill)

    circle(1.05, "#6c7887")
    circle(1.018, "#263545")
    circle(0.98, "#e4e1d8")
    for j in range(d["ticks"] + 1):
        a = d["start"] + j * d["span"] / d["ticks"]
        major = j % 5 == 0 or j == d["ticks"]
        pen.line(
            (xy(0.79 if major else 0.87, a), xy(0.94, a)),
            fill="#243440",
            width=4 if major else 2,
        )
        if major:
            pen.text(
                xy(0.7, a),
                f"{(d['lo'] + (d['hi'] - d['lo']) * j / d['ticks']):g}",
                anchor="mm",
                font_size=16,
                fill="#142331",
            )
    pen.polygon(
        [xy(0.87, angle), xy(0.038, angle - 90), xy(0.038, angle + 90)], fill="#cf392c"
    )
    circle(0.055, "#253749")
    if mode == "annotated":
        pen.text(
            (cx, cy + 0.52 * r),
            f"{d['value']:g}",
            anchor="mm",
            fill="#104e76",
            font_size=28,
        )
    mask = Image.new("L", im.size)
    ImageDraw.Draw(mask).line([xy(0.10, angle), xy(0.87, angle)], fill=255, width=12)
    return im, mask, dict(cx=cx, cy=cy, r=r)


def run(ctx, d):
    need(
        d["lo"] < d["hi"]
        and d["lo"] <= d["value"] <= d["hi"]
        and type(d["ticks"]) == int
        and 10 <= d["ticks"] <= 200,
        "读数越界或量程无效",
    )
    phi = math.radians(d["tilt"])
    offset = d["glass"] * (
        math.tan(phi) - math.tan(math.asin(math.sin(phi) / d["index"]))
    )
    angle = d["start"] + d["span"] * (d["value"] - d["lo"]) / (d["hi"] - d["lo"])
    views = {}
    for mode in ["product", "annotated", "macro"]:
        im, mask, coords = dial(d, mode, angle)
        path = ctx.out / (mode + ".png")
        im.save(path)
        mask.save(ctx.out / (mode + "-mask.png"))
        views[mode] = coords | dict(sha256=sha(path.read_bytes()))
    out = dict(settings=d, angle=angle, offset_mm=offset, views=views)
    dump(ctx, "calibration.json", out)
    return result(
        f"指针 {angle:.2f}° · 平板近似偏移 {offset:.3f} mm",
        warnings=["合成线性表盘，须按实物标定玻璃和机位"],
        **out,
    )
