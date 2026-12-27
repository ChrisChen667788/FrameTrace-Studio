from ..production import *
from .v114 import check, Image, ImageDraw, _font

SPEC = spec(
    "技术字幕版式",
    "用实际字体逐字测量。黄色线为安全区，不印入输出字幕层。",
    text("bg", "底色", "#102633", from_op="v114", from_key="data.bg"),
    text("fg", "字色", "#F0FAFC", from_op="v114", from_key="data.fg"),
    area("line", "字幕", "泵体与轴套的间隙应如何复核？"),
    num("size", "字号 px", 46, 18, 96, step=1),
    num("margin", "水平安全区 %", 10, 5, 30),
)


def run(ctx, d):
    check(d["bg"], d["fg"])
    txt = expect(d["line"], 500)
    im = Image.new("RGBA", (1280, 720))
    p = ImageDraw.Draw(im)
    font = _font(int(d["size"]))
    left = round(1280 * d["margin"] / 100)
    rows = [""]
    for ch in txt:
        if ch == "\n" or font.getlength(rows[-1] + ch) > 1280 - 2 * left:
            rows.append("" if ch == "\n" else ch)
        else:
            rows[-1] += ch
    need(len(rows) <= 2, "超过两行，请拆句或减小字号")
    for i, s in enumerate(rows):
        p.text(
            (640, 635 - (len(rows) - i - 1) * d["size"] * 1.25),
            s,
            font=font,
            fill=d["fg"],
            anchor="md",
        )
    box = im.getbbox()
    need(
        box and box[0] >= left and box[2] <= 1280 - left and box[3] < 660,
        "字形越过安全区",
    )
    im.save(ctx.out / "subtitle.png")
    plate = Image.new("RGB", im.size, d["bg"])
    plate.paste(im, mask=im)
    ImageDraw.Draw(plate).rectangle(
        (left, 55, 1280 - left, 660), outline="#e8ac58", width=2
    )
    plate.save(ctx.out / "preview.png")
    return result(
        f"{len(rows)} 行 · 实测宽度 {box[2] - box[0]} px", bbox=box, lines=rows
    )
