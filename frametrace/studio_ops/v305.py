import math

from PIL import Image, ImageDraw

from .v300 import dump, features, get, number, spec, val

SPEC = spec(
    "零件布光基准图",
    "为本版后续 Blender 工程、动态与多角度棚拍保存主光参数。顶视投影中实线为主灯，蓝色弧线为相机轨迹，灰线为其他棚灯。",
    number("azimuth", "主光方位 °", -42, -175, 175),
    number("power", "主光功率 W", 335, 10, 1500),
    number("height", "主光高度（零件最大尺寸倍数）", 1.5, 0.2, 3),
)


def run(ctx, d):
    yaw = math.radians(val(d["azimuth"], -175, 175))
    key = [4.8 * math.sin(yaw), -4.8 * math.cos(yaw), val(d["height"], 0.2, 3) * 2]
    power = val(d["power"], 10, 1500)
    p = ctx.project.params
    size = max(*features(p)[:2], p["thickness"])
    track = get(ctx)["track"]
    path = [(x * 2 / size, -z * 2 / size) for x, y, z in [f["eye"] for f in track]]
    factor = 320 / max(6, *[math.hypot(*pt) for pt in path])

    def xy(x, y):
        return 400 + x * factor, 400 - y * factor

    im = Image.new("RGB", (800, 800), "#111922")
    draw = ImageDraw.Draw(im)
    for i in range(1, 12):
        r = i * factor
        draw.ellipse((400 - r, 400 - r, 400 + r, 400 + r), outline="#233340")
    draw.line([xy(*p) for p in path], fill="#8eeadc", width=4)
    draw.line([xy(*path[0]), (400, 400)], fill="#62817f", width=1)
    draw.rectangle(
        [
            xy(-features(p)[0] / size, p["thickness"] / size),
            xy(features(p)[0] / size, -p["thickness"] / size),
        ],
        fill="#9baebf",
    )
    for n, (x, y) in enumerate(
        [key[:2], (-1.5, -2.9), (0.25, 0.2), (2.5, 2.2), (-2.5, 1.4), (2.7, -2.9)]
    ):
        a, b = xy(x, y)
        c = "#f1b763" if n == 0 else "#8a9ba6"
        draw.line([(400, 400), (a, b)], fill=c, width=3 if n == 0 else 1)
        draw.ellipse((a - 7, b - 7, a + 7, b + 7), fill=c)
        draw.text(
            (a + 10, b - 8), ["KEY", "STRIP", "TOP", "ICE", "RIM", "AMBER"][n], fill=c
        )
    draw.text(
        (26, 25),
        f"TOP   /   L = {size:g} mm   /   radius tick = {size / 2:g} mm   /   KEY = {power:g} W",
        fill="#fefffd",
    )
    im.save(ctx.out / "lighting.png")
    data = dict(
        key=key,
        power=power,
        key_mm=[v * size / 2 for v in key],
        unit="Blender 棚拍坐标，托盘 X、厚度 -Y、竖直 Z",
    )
    dump(ctx.out, "light.json", data)
    return dict(
        summary="已冻结布光。重新棚拍后生效",
        rows=[
            {
                "主光方向 °": d["azimuth"],
                "功率 W": power,
                "相对棚高 mm": data["key_mm"][2],
            }
        ],
        data=data,
    )
