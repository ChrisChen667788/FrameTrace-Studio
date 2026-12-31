"""可复核的工业静帧技术测量。仅比较相同渲染条件，无审美分或制造验收。"""

import math
from itertools import accumulate, pairwise
from pathlib import Path

from PIL import Image, ImageChops

LUMA = (0.2126, 0.7152, 0.0722, 0)


def _gray(path: Path, *, mask: bool) -> Image.Image:
    """输入须为单张 8 位 PNG。拒绝 Pillow 会静默压为 8 位的高位深 RGB。"""
    try:
        with path.open("rb") as raw:
            header = raw.read(25)
            raw.seek(0)
            with Image.open(raw, formats=["PNG"]) as im:
                if (
                    header[24] != 8
                    or im.n_frames != 1
                    or im.width * im.height > 16777216
                ):
                    raise ValueError("仅支持单张 8 位 PNG，最大 16777216 像素")
                if not mask:
                    if (
                        im.mode not in ("RGB", "RGBA")
                        or (
                            im.mode == "RGBA"
                            and im.getchannel("A").getextrema() != (255, 255)
                        )
                        or "transparency" in im.info
                    ):
                        raise ValueError("主图需合成为不透明 RGB")
                    return im.convert("RGB").convert("L", LUMA)
                if im.mode == "L":
                    return im.copy()
                if im.mode not in ("RGB", "RGBA"):
                    raise ValueError("需要灰度遮罩")
                gray = im.getchannel("R")
                for channel in ("G", "B"):
                    if ImageChops.difference(gray, im.getchannel(channel)).getbbox():
                        raise ValueError("遮罩颜色通道必须相同")
                return gray
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法解码 PNG") from exc


def _edge(luma, matte):
    """水平、竖直相邻且分属内外的像素对，一对一票，含内孔，不跨图像边界。"""
    w, h = matte.size
    delta = count = 0
    for dx, dy in ((1, 0), (0, 1)):
        if w <= dx or h <= dy:
            continue
        a, b = (0, 0, w - dx, h - dy), (dx, dy, w, h)
        crossing = ImageChops.difference(matte.crop(a), matte.crop(b))
        diff = ImageChops.difference(luma.crop(a), luma.crop(b))
        hist = diff.histogram(crossing)
        delta += sum(i * n for i, n in enumerate(hist))
        count += sum(hist)
    return round(delta / count, 5)


def measure(image: Path, mask: Path) -> dict:
    """白色为主体。以 Rec.709 系数测量显示码值，非 HDR 或物理动态范围。

    百分比范围 0–100，亮度及其差值范围 0–255。明暗剪切指主体中接近
    黑白端点的比例，不代表原始渲染通道已饱和。分位数采用最近秩法。
    """
    luma = _gray(image, mask=False)
    matte = _gray(mask, mask=True).point([0] * 128 + [255] * 128)
    if luma.size != matte.size:
        raise ValueError("主图与遮罩分辨率不一致")
    w, h = luma.size
    hist = luma.histogram(matte)
    total = sum(hist)
    if not 0 < total < w * h:
        raise ValueError("遮罩必须同时含主体和背景")
    left, top, right, bottom = matte.getbbox()
    x = min(left, w - right)
    y = min(top, h - bottom)
    cdf = list(accumulate(hist))

    def percentile(p):
        return next(i for i, n in enumerate(cdf) if n * 100 >= p * total)

    lo, hi = percentile(5), percentile(95)
    return {
        "width": w,
        "height": h,
        "subject_pct": round(100 * total / (w * h), 5),
        "min_margin_px": min(x, y),
        "min_margin_pct": round(100 * min(x / w, y / h), 5),
        "shadow_clip_pct": round(100 * sum(hist[:3]) / total, 5),
        "highlight_clip_pct": round(100 * sum(hist[253:]) / total, 5),
        "luma_p05": lo,
        "luma_p50": percentile(50),
        "luma_p95": hi,
        "luma_span": hi - lo,
        "edge_contrast": _edge(luma, matte),
    }


def _angular_step(a, b, fps):
    # 以视轴在单位球面上的最短旋转计，避免跨过 ±180° 时误报跳变。
    x, y, z = a
    u, v, w = b
    cross = (y * w - z * v, z * u - x * w, x * v - y * u)
    sine = math.hypot(*cross)
    cosine = x * u + y * v + z * w
    if sine < 1e-12:
        if cosine < 0:
            raise ValueError("相邻帧视轴反向，最短旋转轴不唯一")
        return (0.0, 0.0, 0.0)
    scale = math.degrees(math.atan2(sine, cosine)) * fps / sine
    return tuple(value * scale for value in cross)


def motion(samples, fps=24) -> dict:
    """传入连续等间隔的每帧方位角、仰角（度）、焦距（毫米）、占比（0–1）。

    以相邻视轴旋转矢量的一阶差分计算峰值角加速度，含方向变化。
    占比变化率单位为百分点/秒。此项仅反映相机计划，不含滚转或成片卡顿。
    """

    def valid(x):
        return type(x) in (int, float) and -1e6 <= x <= 1e6

    if not valid(fps) or fps <= 0:
        raise ValueError("帧率无效")
    if not isinstance(samples, (list, tuple)) or len(samples) < 3:
        raise ValueError("至少需要三个连续帧")
    rays = []
    for row in samples:
        if (
            not isinstance(row, (list, tuple))
            or len(row) != 4
            or not all(map(valid, row))
        ):
            raise ValueError("每帧需四个有限相机参数")
        az, el, focal, fill = row
        if not -90 <= el <= 90 or focal <= 0 or not 0 < fill <= 1:
            raise ValueError("仰角、焦距或占比越界")
        az, el = math.radians(az), math.radians(el)
        rays.append(
            (math.cos(az) * math.cos(el), math.sin(az) * math.cos(el), math.sin(el))
        )
    rates = [_angular_step(a, b, fps) for a, b in pairwise(rays)]
    speeds = [math.hypot(*v) for v in rates]
    return {
        "frames": len(samples),
        "travel_deg": round(math.fsum(speeds) / fps, 6),
        "peak_deg_per_s": round(max(speeds), 6),
        "peak_accel_deg_per_s2": round(
            max(math.dist(a, b) for a, b in pairwise(rates)) * fps, 6
        ),
        "peak_focal_mm_per_s": round(
            max(abs(b[2] - a[2]) for a, b in pairwise(samples)) * fps, 6
        ),
        "peak_fill_pct_per_s": round(
            max(abs(b[3] - a[3]) for a, b in pairwise(samples)) * fps * 100, 6
        ),
    }
