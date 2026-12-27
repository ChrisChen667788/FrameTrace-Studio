from ..production import *

SPEC = spec(
    "逆流换热算例",
    "稳态、无相变和热损，外部调节保持换热量。核算两端温差。",
    num("q", "换热量 kW", 20),
    num("cold", "冷侧入口 °C", 30, -273, 5000),
    num("hot", "热侧入口 °C", 95, -273, 5000),
    num("cc", "冷侧热容流率 kW/K", 1),
    num("ch", "热侧热容流率 kW/K", 2),
    toggle("steady", "满足上述教学边界", True),
)


def run(ctx, d):
    from PIL import Image, ImageDraw

    q, c, h, a, b = [real(d[k]) for k in ["q", "cold", "hot", "cc", "ch"]]
    need(d["steady"] and min(q, a, b) > 0, "核对稳态、固定热量和热容流率")
    co = c + q / a
    ho = h - q / b
    need(co < h and ho > c, "端部温差不足，给定热量不成立")
    x, y = h - co, ho - c
    lm = x if abs(x - y) < 1e-8 else (x - y) / math.log(x / y)
    im = Image.new("RGB", (980, 420), "#14222e")
    pen = ImageDraw.Draw(im)
    for start, end, col, side in [(h, ho, "#ffa05a", 1), (co, c, "#6bded7", -1)]:
        points = [
            (80, 340 - 260 * (start - c) / (h - c)),
            (900, 340 - 260 * (end - c) / (h - c)),
        ]
        pen.line(points, col, 5)
        for (xx, yy), value in zip(points, [start, end]):
            pen.text((xx - 34, yy - 34), f"{value:g} C", fill=col, font_size=21)
        l = (points[0][1] + points[1][1]) / 2
        pen.polygon(
            [
                (510 + side * 14, l),
                (510 - side * 12, l + 12),
                (510 - side * 12, l - 12),
            ],
            fill=col,
        )
    pen.text(
        (80, 380), f"Counterflow  /  Q {q:g} kW   /   LMTD {lm:.3f} K", font_size=19
    )
    im.save(ctx.out / "counterflow.png")
    rows = [
        {"侧别": "冷侧", "入口 °C": c, "出口 °C": co, "换热量 kW": q},
        {"侧别": "热侧", "入口 °C": h, "出口 °C": ho, "换热量 kW": -q},
    ]
    return result(
        f"冷侧出口 {c:g} + {q:g} / {a:g} = {co:g} °C",
        rows,
        cold_out=co,
        hot_out=ho,
        lmtd=lm,
    )
