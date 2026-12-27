"""Progressive screen-space ink in a 1280×720 coordinate system."""

from PIL import ImageDraw
from .production import need, seq

COLORS = ("#88E5D3", "#FFCA78", "#FF837D", "#FFFFFF")


def stroke(raw, frames):
    need(
        type(raw) is dict
        and set(raw) == {"start", "duration", "color", "width", "points"},
        "笔迹字段不完整",
    )
    start, duration = raw["start"], raw["duration"]
    need(
        type(start) is int
        and type(duration) is int
        and 0 <= start < frames
        and 1 <= duration <= min(144, frames - start),
        "笔迹时段越界",
    )
    need(
        raw["color"] in COLORS
        and type(raw["width"]) is int
        and 2 <= raw["width"] <= 24,
        "笔迹颜色或线宽不受支持",
    )
    points = seq(raw["points"], 512)
    need(
        len(points) >= 2
        and all(
            type(p) is list
            and len(p) == 2
            and all(type(v) is int for v in p)
            and 0 <= p[0] < 1280
            and 0 <= p[1] < 720
            for p in points
        ),
        "笔迹须由画内 2 至 512 个整点组成",
    )
    return raw


def draw_ink(image, strokes, frame):
    if not strokes:
        return image
    # A still-frame card may be shared across all frames. Keep it immutable.
    target = image.copy()
    g = ImageDraw.Draw(target)
    scale = image.width / 1280
    for s in strokes:
        if frame < s["start"]:
            continue
        n = len(s["points"])
        count = min(n, 1 + (n - 1) * (frame - s["start"] + 1) // s["duration"])
        pts = [(round(x * scale), round(y * scale)) for x, y in s["points"][:count]]
        width = max(1, round(s["width"] * scale))
        g.line(pts, fill=s["color"], width=width, joint="curve")
        for x, y in (pts[0], pts[-1]):
            r = width // 2
            g.ellipse((x - r, y - r, x + r, y + r), fill=s["color"])
    return target
