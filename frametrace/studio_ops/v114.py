from ..production import *
from PIL import Image, ImageDraw
from ..media import _font


def luminance(s):
    need(re.fullmatch(r"#[0-9a-fA-F]{6}", s), "颜色使用 #RRGGBB")

    def linear(x):
        return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4

    return sum(
        w * linear(int(s[i : i + 2], 16) / 255)
        for w, i in zip((0.2126, 0.7152, 0.0722), (1, 3, 5))
    )


def check(bg, fg):
    a, b = sorted((luminance(bg), luminance(fg)))
    ratio = (b + 0.05) / (a + 0.05)
    need(ratio >= 4.5, "正文与背景对比不足 4.5，请更换颜色")
    return ratio


SPEC = spec(
    "品牌母版与校色",
    "每份母版有独立快照。用正文与背景相对亮度比筛查可读性。",
    text("name", "名称", "工程讲解"),
    text("bg", "背景色", "#102633"),
    text("fg", "正文色", "#F0FAFC"),
    text("accent", "强调色", "#91EDD6"),
    num("scale", "标题比例", 1.4, 1.1, 2),
)


def run(ctx, d):
    title = expect(d["name"], 15)
    r = check(d["bg"], d["fg"])
    luminance(d["accent"])
    im = Image.new("RGB", (1200, 440), d["bg"])
    p = ImageDraw.Draw(im)
    p.rectangle((70, 66, 148, 75), d["accent"])
    p.text((70, 120), title, d["fg"], _font(round(42 * d["scale"]), True))
    p.text((70, 275), ctx.project.title, d["fg"], _font(42))
    im.save(ctx.out / "palette.png")
    dump(ctx, "style.json", d)
    (ctx.out / "theme.css").write_text(
        ":root{"
        + "".join("--ft-" + k + ":" + d[k] + ";" for k in ("bg", "fg", "accent"))
        + "}"
    )
    return result(f"正文对比度 {r:.2f} ∶ 1", contrast=r, **d)
