import math

from PIL import Image, ImageDraw

from .v300 import choice, features, get, number, project, spec, val
from .v314 import rect

SPEC = spec(
    "关键特征保护层",
    "按本版轨迹将正面开孔投影为白色保护区。帧号从零开始，可增补铭牌和刻度区域。仅适用于正面可见且机位一致的视图。",
    number("frame", "镜内帧", 0, 0, 287, True),
    choice("width", "画幅宽度", "1280", "960", "1920"),
    number("pad", "保护边缘 px", 4, 0, 64, True),
    dict(key="boxes", label="铭牌矩形列表，归一化左上右下", default=[], type="json"),
)


def edge(p, f, k, w, h):
    _, _, r, xy = features(p)
    if not 0 <= k <= len(xy):
        raise ValueError("特征号不在模型上")
    if k:
        x, y = xy[k - 1]
        r = p["hole_diameter"] / 2
    else:
        x, y = 0, 0
    pts = []
    if f["eye"][2] <= p["thickness"] / 2:
        raise ValueError("此帧不在零件正面，不能套用正面遮罩")
    for i in range(72):
        t = 2 * math.pi * i / 72
        a, b = project(
            f, [x + r * math.cos(t), y + r * math.sin(t), p["thickness"] / 2]
        )
        pts.append((round(a * w), round(b * h)))
    return pts + [pts[0]]


def run(ctx, d):
    frames = get(ctx)["track"]
    n = val(d["frame"], 0, len(frames) - 1, True)
    pad = val(d["pad"], 0, 64, True)
    if d["width"] not in ["1280", "960", "1920"]:
        raise ValueError("画幅无效")
    w = int(d["width"])
    h = w * 9 // 16
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    p = ctx.project.params
    boxes = d["boxes"]
    if not isinstance(boxes, list) or len(boxes) > 40:
        raise ValueError("最多 40 个区域")
    for box in boxes:
        l, t, r, b = rect(box, (w, h))
        draw.rectangle((l, t, r - 1, b - 1), fill=255)
    count = len(features(p)[-1]) + 1
    for k in range(count):
        pts = edge(p, frames[n], k, w, h)
        if any(not 0 <= x < w or not 0 <= y < h for x, y in pts):
            raise ValueError(f"特征 {k} 出画，请改用广角或后退机位")
        draw.polygon(pts, fill=255)
        if pad:
            draw.line(pts, fill=255, width=2 * pad + 1, joint="curve")
    mask.save(ctx.out / "protect.png")
    coverage = mask.histogram()[255] / (w * h)
    return dict(
        summary=f"{count} 处开孔 · {len(boxes)} 个附加区域 · 保护 {coverage:.1%}",
        data=dict(frame=n, width=w, coverage=coverage),
    )
