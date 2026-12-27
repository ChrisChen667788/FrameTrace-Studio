from ..production import *

from .n017 import previous, sha
from PIL import Image, ImageChops
from io import BytesIO

SPEC = spec(
    "指针视觉回读与高光复核",
    "逐张分析红色指针像素和保护遮罩。允许替换同机位微距图检查遮挡、颜色和读数漂移。",
    upload("file", "替换微距图 PNG", ".png", False),
    num("tolerance", "允许读数误差", 0.45, 0, 100, step=0.01),
    num("glare", "高光上限 %", 3, 0, 100, step=0.1),
)


def read(im, mask, view, d):
    x0, y0, r = [view[k] for k in ("cx", "cy", "r")]
    need(im.size == mask.size, "机位或分辨率变化")
    im = im.convert("RGB")
    red, green, blue = im.split()
    hot = ImageChops.darker(red, ImageChops.darker(green, blue)).point(
        lambda v: 255 if v > 244 else 0
    )
    fraction = (
        100 * ImageChops.multiply(mask, hot).histogram()[255] / mask.histogram()[255]
    )
    ink = ImageChops.subtract(red, ImageChops.lighter(green, blue)).point(
        lambda v: 255 if v > 80 else 0
    )
    xx = yy = count = 0
    if box := ink.getbbox():
        pixels = ink.load()
        for y in range(box[1], box[3]):
            for x in range(box[0], box[2]):
                if pixels[x, y] and 0.25 * r < math.hypot(x - x0, y - y0) < 0.9 * r:
                    xx += x + 0.5 - x0
                    yy += y + 0.5 - y0
                    count += 1
    obs = None
    if count > r * 0.5 and math.hypot(xx, yy) > count * r * 0.25:
        angle = math.degrees(math.atan2(yy, xx)) - d["start"]
        angle = (angle + (360 - d["span"]) / 2) % 360 - (360 - d["span"]) / 2
        obs = d["lo"] + (d["hi"] - d["lo"]) * angle / d["span"]
    return obs, fraction


def run(ctx, d):
    a = previous(ctx, "n042")
    settings = a["settings"]
    rows = []
    bad = []
    for mode, v in a["views"].items():
        raw = (
            d["file"]
            if mode == "macro" and d["file"]
            else ctx.file("n042", mode + ".png").read_bytes()
        )
        with (
            Image.open(BytesIO(raw)) as im,
            Image.open(ctx.file("n042", mode + "-mask.png")) as mask,
        ):
            need(
                im.format == "PNG"
                and im.size == mask.size
                and (
                    not "A" in im.getbands()
                    or im.getchannel("A").getextrema() == (255, 255)
                )
                and "transparency" not in im.info,
                "需要同尺寸不透明 PNG",
            )
            value, glare = read(im, mask, v, settings)
        ok = (
            value is not None
            and abs(value - settings["value"]) <= d["tolerance"]
            and glare <= d["glare"]
        )
        rows.append(
            dict(view=mode, reading=value, glare_pct=glare, passed=ok, sha256=sha(raw))
        )
        if not ok:
            bad.append(mode)
    out = dict(calibration=fingerprint(a), views=rows, passed=not bad)
    dump(ctx, "optical-check.json", out)
    return result(
        "请复查 " + ",".join(bad) if bad else "三机位指针回读一致", rows, **out
    )
