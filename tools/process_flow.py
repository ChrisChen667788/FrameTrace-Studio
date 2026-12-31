"""Five-second schematic of a single steady-state cyclone balance at 24 fps."""

import itertools
import math
from bisect import bisect_right
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from frametrace.slurry_balance import calculate, example

SIZE = 1280, 720
_SCALE = 2
_AQUA = "#65DFEA"
_GOLD = "#F7BB60"
_WHITE = "#F1F4F4"
_MUTED = "#A1B6C2"
_EDGE = "#7594A4"
_METAL = "#203746"
_DARK = "#10232F"


def rates():
    """Labels use only the streams and units in the synthetic cyclone example."""
    data = calculate(example())
    if not data["ok"] or any(
        phase["residual"] != "0" for phase in data["totals"].values()
    ):
        raise ValueError("分级机教学数据不守恒")
    streams = {row["id"]: row for row in data["rows"]}
    if set(streams) != {"feed", "over", "under"} or any(
        row["direction"] != ("in" if name == "feed" else "out")
        for name, row in streams.items()
    ):
        raise ValueError("旋流器流向与教学图不符")
    return {
        name: (row["kg_s"], row["solid_kg_s"], row["liquid_kg_s"])
        for name, row in streams.items()
    }


def _p(*values):
    return tuple(round(_SCALE * v) for v in values)


@lru_cache(maxsize=24)
def _font(path, size, weight):
    return ImageFont.truetype(path, _SCALE * size, index=weight)


class _Art:
    def __init__(self, image, path):
        self.draw = ImageDraw.Draw(image)
        self.path = path

    def line(self, pts, color, width=1.5):
        self.draw.line(
            [_p(*pt) for pt in pts],
            fill=color,
            width=round(width * _SCALE),
            joint="curve",
        )

    def oval(self, x, y, rx, ry, color, edge=None, width=1.5):
        self.draw.ellipse(
            _p(x - rx, y - ry, x + rx, y + ry),
            fill=color,
            outline=edge,
            width=round(width * _SCALE),
        )

    def rect(self, x, y, w, h, color, edge=None, rad=2, width=1):
        self.draw.rounded_rectangle(
            _p(x, y, x + w, y + h),
            radius=round(rad * _SCALE),
            fill=color,
            outline=edge,
            width=round(width * _SCALE),
        )

    def shape(self, points, fill, edge=None, width=1.5):
        self.draw.polygon([_p(*pt) for pt in points], fill=fill)
        if edge:
            self.line([*points, points[0]], edge, width)

    def type(self, x, y, text, size=20, color=_WHITE, weight=7, anchor="lm"):
        self.draw.text(
            _p(x, y),
            text,
            font=_font(self.path, size, weight),
            anchor=anchor,
            fill=color,
        )


@lru_cache(maxsize=1)
def _backdrop():
    base = Image.new("RGB", _p(*SIZE))
    draw = ImageDraw.Draw(base)
    for y in range(base.height):
        shade = math.sin(math.pi * y / base.height)
        draw.line(
            (0, y, base.width, y),
            (round(10 + 4 * shade), round(19 + 12 * shade), round(27 + 15 * shade)),
        )
    art = _Art(base, None)
    for x in range(40, 1250, 24):
        for y in range(130, 594, 24):
            art.oval(x, y, 0.6, 0.6, "#223640")
    art.line([(56, 114), (1224, 114)], "#2C424D", 1)
    art.line([(56, 610), (1224, 610)], "#2C424D", 1)
    return base


@lru_cache(maxsize=4)
def _route(waypoints):
    """A polyline with quadratic corners parametrized by distance."""
    points = [waypoints[0]]
    for a, v, b in zip(waypoints, waypoints[1:], waypoints[2:], strict=False):
        r = min(18, math.dist(a, v) / 2, math.dist(v, b) / 2)

        def offset(point, vertex=v, radius=r):
            return tuple(
                vi + radius * (p - vi) / math.dist(point, vertex)
                for vi, p in zip(vertex, point, strict=True)
            )

        c, d = offset(a), offset(b)
        for i in range(13):
            t = i / 12
            points.append(
                tuple(
                    (1 - t) ** 2 * start + 2 * (1 - t) * t * middle + t**2 * end
                    for start, middle, end in zip(c, v, d, strict=True)
                )
            )
    points.append(waypoints[-1])
    distances = [0]
    for a, b in itertools.pairwise(points):
        distances.append(distances[-1] + math.dist(a, b))
    return points, distances


def _stream(art, waypoints, t, solid_fraction, speed, arrows):
    path, distances = _route(waypoints)
    length = distances[-1]
    art.line(path, "#517483", 23)
    art.line(path, "#12222C", 20)
    art.line(path, "#135062", 15)
    art.line(path, "#1D6473", 9)

    def at(distance):
        i = bisect_right(distances, distance) - 1
        u = (distance - distances[i]) / (distances[i + 1] - distances[i])
        a, b = path[i], path[i + 1]
        angle = math.atan2(b[1] - a[1], b[0] - a[0])
        return (a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, angle)

    # Glyphs show direction, not counts of real particles. Solids and water
    # share the same carrier velocity in this illustration.
    n = round(length / 15)
    for j in range(n):
        dist = (j * length / n + t * speed) % length
        x, y, r = at(dist)
        dx, dy = math.cos(r), math.sin(r)
        slide = 3.6 * math.sin(17.3 * j + t * 4)
        x -= dy * slide
        y += dx * slide
        if (j * 0.61803399) % 1 < solid_fraction:
            art.oval(x, y, 3.2, 3.2, _GOLD)
        else:
            art.line([(x - 4 * dx, y - 4 * dy), (x + 4 * dx, y + 4 * dy)], _AQUA, 2)
    for x, y, dx, dy in arrows:
        art.shape(
            [
                (x + 8 * dx, y + 8 * dy),
                (x - 7 * dx - 8 * dy, y - 7 * dy + 8 * dx),
                (x - 4 * dx, y - 4 * dy),
                (x - 7 * dx + 8 * dy, y - 7 * dy - 8 * dx),
            ],
            _WHITE,
        )


def _mill(art, t):
    for x in (137, 315):
        art.shape(
            [(x, 357), (x + 19, 357), (x + 35, 425), (x - 12, 425)], _METAL, _EDGE
        )
        art.rect(x - 16, 425, 56, 8, "#364E5D", _EDGE)
    art.rect(112, 310, 276, 46, "#264353", _EDGE, 5)
    art.rect(132, 304, 15, 58, "#355268", _EDGE)
    art.rect(350, 304, 15, 58, "#355268", _EDGE)
    art.oval(331, 333, 22, 86, "#2C4A5E", _EDGE)
    art.rect(173, 247, 158, 172, "#203A4B", _EDGE)
    for side in (167, 308):
        art.rect(side, 244, 16, 178, "#365667", _EDGE, 3)
    art.oval(169, 333, 27, 88, "#254252", _EDGE)
    art.oval(169, 333, 21, 76, "#152D3C", _EDGE)
    art.oval(169, 333, 12, 35, "#294857", _EDGE)
    for i in range(12):
        a = math.tau * i / 12 + 0.57 * t
        art.oval(169 + 23.4 * math.cos(a), 333 + 82 * math.sin(a), 1.8, 1.8, "#A6C1C9")
    art.rect(145, 317, 21, 32, "#1C3A48", _EDGE, 3)
    art.rect(196, 257, 106, 152, _DARK, "#466579", 8)
    for y in (273, 301, 329, 357, 385):
        for x in (188, 313):
            art.oval(x, y, 2.1, 2.1, _EDGE)
    wave = [
        (199 + i * 2, 352 + 2 * math.sin(i * 0.33 + t * 6) - i * 0.18)
        for i in range(51)
    ]
    art.shape([*wave, (299, 400), (296, 405), (203, 405), (199, 400)], "#1F5966")
    art.line(wave, _AQUA, 1.5)
    for i in range(34):
        s = (i * 0.618 + t * (0.42 + 0.017 * (i % 6))) % 1
        right = 283 + 9 * math.sin(i * 4.18)
        left = 217 + 9 * math.cos(i * 3.73)
        high = 296 + 52 * math.sin(3.7 * i) ** 2
        low = 373 + 23 * math.cos(i * 1.3) ** 2
        # Lift at the liner, cascade downward, then travel under the bed.
        if s < 0.38:
            u = s / 0.38
            x = left + 4 * math.sin(math.pi * u)
            y = low + (high - low) * u
        elif s < 0.65:
            u = (s - 0.38) / 0.27
            x = left + (right - left) * u
            y = high + (low - high) * u * u
        else:
            u = (s - 0.65) / 0.35
            x = right + (left - right) * u
            y = low + 3 * math.sin(math.pi * u)
        r = 4 + i % 3
        art.oval(x, y, r, r, "#67879A", "#BFDAE2", 1)
        art.oval(x - 1, y - 2, 1.1, 1.1, _WHITE)
    for i in range(30):
        x = 206 + (i * 53 + t * 19) % 85
        y = 375 + 21 * math.sin(i * 1.2 + t * 3.2)
        art.oval(x, y, 2.2, 2.2, _GOLD)


def _cyclone(art, t):
    # The outer vortex descends along the cone. The inner vortex rises to
    # the overflow pipe. Their azimuthal motion has the same handedness.
    art.rect(682, 199, 45, 40, _METAL, _EDGE)
    art.rect(689, 454, 31, 38, _METAL, _EDGE)
    art.shape(
        [(633, 225), (776, 225), (776, 315), (720, 456), (689, 456), (633, 315)],
        "#213D4A",
        _EDGE,
        2,
    )
    art.shape(
        [(644, 235), (765, 235), (765, 315), (713, 454), (696, 454), (644, 315)],
        "#12303C",
    )
    for y in (222, 308):
        art.rect(624, y, 161, 10, "#35596A", "#8BA9B7", 2)
        for x in range(632, 782, 16):
            art.oval(x, y + 5, 1.7, 1.7, "#A0B5BD")
    art.rect(619, 251, 25, 39, _METAL, _EDGE)
    art.rect(692, 222, 25, 65, "#176071", _AQUA, 2)
    for i in range(4):
        trace = []
        for j in range(101):
            f = j / 100
            r = 55 - max(0, (f - 0.29) / 0.71) * 46
            a = math.tau * (f * 3.35 + t * 0.81 + i * 0.25)
            trace.append((705 + r * math.cos(a), 255 + f * 194 + 7 * math.sin(a)))
        art.line(trace, "#326272" if i % 2 == 0 else "#235265", 1.5)
    for i in range(65):
        f = (i / 65 + t * 0.63) % 1
        r = (54 - max(0, (f - 0.29) / 0.71) * 47) * (0.79 + 0.2 * math.cos(i * 11))
        a = math.tau * (f * 3.35 - t * 0.65 + i * 0.25)
        x = 705 + math.cos(a) * r
        y = 255 + f * 194 + 5 * math.sin(a)
        art.oval(x, y, 2.7, 2.7, _GOLD if i % 4 else _AQUA)
    for i in range(29):
        f = (i / 29 + t * 0.75) % 1
        a = math.tau * (-f * 2.3 + t * 3.45 + i * 0.25)
        x = 705 + math.cos(a) * (4 + f * 4)
        y = 412 - f * 200
        art.oval(x, y, 2, 2, _AQUA if i % 5 else _GOLD)


def _float_cell(art, t):
    art.rect(992, 305, 203, 16, "#284751", _EDGE)
    art.rect(1082, 249, 26, 70, _METAL, _EDGE)
    art.rect(1120, 276, 42, 29, "#2C4958", _EDGE, 4)
    art.shape([(985, 318), (1201, 318), (1186, 437), (1001, 437)], "#192F3D", _EDGE, 2)
    art.shape([(997, 343), (1189, 343), (1179, 428), (1008, 428)], "#1F5565")
    art.line([(1141, 305), (1141, 402)], "#73919C", 6)
    for i in range(45):
        f = (i / 45 + t * 0.49) % 1
        x = 1018 + (i * 31) % 151 + 5 * math.cos(5 * f + i)
        y = 420 - 81 * f
        if i % 4:
            r = 1.5 + f * 2.6
            art.oval(x, y, r, r, None, _AQUA, 1)
        else:
            art.oval(x, y, 2.6, 2.6, _GOLD)
    arm = 29 * math.cos(t * 8)
    art.line([(1141 - arm, 401), (1141 + arm, 401)], "#B0C8D1", 5)
    for i in range(24):
        x = 1000 + 8 * i
        y = 341 + 3 * math.sin(i * 0.7 + t * 3)
        art.oval(x, y, 4.9, 4.9, "#467A83", "#91C1C0", 1)


def _label(art, x, y, label, rate):
    total, solid, water = rate
    art.type(x, y, label, 22, _WHITE, 11)
    art.type(x + 56, y, total + " kg/s", 21, _WHITE, 7)
    art.type(x, y + 31, "固 " + solid, 19, _GOLD)
    art.type(x + 74, y + 31, "水 " + water, 19, _AQUA)


def frame(index, font_path):
    """Render one RGB frame. font_path must point at a PingFang collection."""
    if type(index) is not int or not 0 <= index < 120:
        raise ValueError("闭路分级动效帧号须为 0 到 119")
    flows = rates()
    t = index / 24
    # The ideal closed circuit has no other inlet or loss. New solids
    # and water replace the two phases discharged with overflow.
    flows["fresh"] = flows["over"]
    image = _backdrop().copy()
    art = _Art(image, str(font_path))
    art.type(56, 61, "磨矿与旋流分级", 38, _WHITE, 11)
    art.type(365, 65, "底流返回再磨，溢流进入浮选", 23, _MUTED, 3)
    art.oval(936, 64, 5, 5, _GOLD)
    art.type(952, 64, "固体", 19, _GOLD)
    art.line([(1022, 64), (1034, 64)], _AQUA, 3)
    art.type(1045, 64, "水", 19, _AQUA)
    art.type(1222, 64, "质量流量  kg/s", 18, _MUTED, 3, "rm")
    for name, route, speed, marks in [
        ("fresh", ((84, 219), (84, 333), (125, 333)), 122, [(84, 267, 0, 1)]),
        (
            "feed",
            ((373, 333), (476, 333), (476, 271), (635, 271)),
            145,
            [(427, 333, 1, 0), (551, 271, 1, 0)],
        ),
        (
            "over",
            ((705, 205), (705, 169), (1095, 169), (1095, 264)),
            154,
            [(863, 169, 1, 0), (1095, 222, 0, 1)],
        ),
        (
            "under",
            ((705, 481), (705, 559), (84, 559), (84, 333), (125, 333)),
            174,
            [(705, 520, 0, 1), (387, 559, -1, 0), (84, 426, 0, -1)],
        ),
    ]:
        frac = float(flows[name][1]) / float(flows[name][0])
        _stream(art, route, t, frac, speed, marks)
    art.oval(87, 333, 12, 12, "#325363", _EDGE)
    art.line([(82, 333), (92, 333)], _WHITE, 2)
    art.line([(87, 328), (87, 338)], _WHITE, 2)
    _mill(art, t)
    _cyclone(art, t)
    _float_cell(art, t)
    _label(art, 49, 157, "补入", flows["fresh"])
    _label(art, 417, 375, "入料", flows["feed"])
    _label(art, 835, 220, "溢流", flows["over"])
    _label(art, 420, 493, "底流", flows["under"])
    for x, y, label in [
        (268, 193, "球磨机"),
        (885, 361, "水力旋流器"),
        (1093, 482, "浮选槽"),
    ]:
        art.type(x, y, label, 25, _WHITE, 11, "mm")
    art.line([(763, 355), (799, 355)], _EDGE, 1.5)
    art.oval(761, 355, 3, 3, _EDGE)
    art.type(57, 662, "分级收支", 21, _WHITE, 11)
    for x, phase, title, color in [(207, 1, "固体", _GOLD), (486, 2, "水", _AQUA)]:
        expr = "  =  ".join(
            (
                flows["feed"][phase],
                "  +  ".join([flows["under"][phase], flows["over"][phase]]),
            )
        )
        art.type(x, 662, title + "   " + expr, 22, color)
    art.type(1224, 662, "稳态教学示例 · 非现场数据", 19, _MUTED, 3, "rm")
    return image.resize(SIZE, Image.Resampling.LANCZOS)
