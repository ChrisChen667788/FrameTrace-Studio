"""Source-bound image and surface measurements. No writes to authoring assets.

Colors are uncalibrated encoded appearance. Local contrast, tint and coating
variation are review signals only, never a metallic, roughness or wear label.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image, ImageOps

from .cg_field import Source, number, require


def cpu():
    """Optional dependencies for the optical study; no GPU contexts or downloads."""
    try:
        import cv2
        import numpy
    except ImportError as exc:
        raise ValueError("光学分析需要本机 NumPy 与 OpenCV CPU 组件") from exc
    # On Apple GCD one still reports the hardware thread count. Zero disables parallel regions.
    cv2.setNumThreads(0)
    cv2.ocl.setUseOpenCL(False)
    return cv2, numpy


def intrinsic(size, tags, orientation):
    """EXIF pixel density, focal length and format establish a prior only."""
    width, height = size
    require(type(orientation) is int and orientation in range(1, 9), "EXIF 方向无效")
    require(
        tags.get(40962, width) == width and tags.get(40963, height) == height,
        "EXIF 与图像尺寸不同，需原图",
    )
    unit = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}.get(tags.get(41488))
    require(unit is not None, "缺少有效焦平面单位")

    def value(tag, a, b):
        raw = tags.get(tag)
        require(
            raw is not None and not isinstance(raw, (str, bool, bytes)),
            "缺少相机元数据",
        )
        return number(float(raw), a, b)

    mm = value(37386, 0.1, 3000)
    px, py = [value(tag, 0.001, 1e7) / unit for tag in (41486, 41487)]
    require(0.8 <= px / py <= 1.25, "像素纵横比例异常")
    if orientation >= 5:
        width, height, px, py = height, width, py, px
    fx, fy = mm * px, mm * py
    sensor = [width / px, height / py]
    require(all(0.5 <= n <= 200 for n in sensor), "焦平面尺寸无效")
    return {
        "display_size": [width, height],
        "focal_mm": mm,
        "format_mm_estimate": sensor,
        "fov_deg": [math.degrees(2 * math.atan(side / (2 * mm))) for side in sensor],
        "K": [[fx, 0.0, (width - 1) / 2], [0.0, fy, (height - 1) / 2], [0.0, 0.0, 1.0]],
        "distortion": None,
        "basis": "exif_centered_uncalibrated",
    }


def resize_K(camera, size):
    """Pixel-center mapping for an uncropped resize, including odd output sizes."""
    _, np = cpu()
    w, h = camera["display_size"]
    sx, sy = size[0] / w, size[1] / h
    require(min(sx, sy) > 0 and abs(sx / sy - 1) < 0.005, "只接受等比缩放")
    return np.array(
        [[sx, 0, 0.5 * sx - 0.5], [0, sy, 0.5 * sy - 0.5], [0, 0, 1.0]]
    ) @ np.asarray(camera["K"], np.float64)


def bounds(rect, size, minimum=32):
    require(
        type(rect) is list and len(rect) == 4 and all(type(v) is int for v in rect),
        "ROI 使用整数像素",
    )
    x, y, u, v = rect
    require(
        0 <= x < u <= size[0]
        and 0 <= y < v <= size[1]
        and min(u - x, v - y) >= minimum,
        "ROI 越界或过小",
    )
    return x, y, u, v


@dataclass
class Frame:
    pixels: object
    info: dict


def photo(source: Source, reduction=4):
    _, np = cpu()
    source.as_kind("field_image", "nameplate", "camera_original").check()
    require(type(reduction) is int and reduction in (1, 2, 4, 8), "不支持的采样比例")
    with Image.open(source.path, formats=["JPEG"]) as im:
        require(
            im.width * im.height <= 72000000
            and min(im.size) >= 128
            and im.mode == "RGB",
            "需要适当尺寸的 RGB 原片",
        )
        tags = im.getexif()
        ex = tags.get_ifd(34665)
        orientation = tags.get(274, 1)
        camera = intrinsic(im.size, ex, orientation)
        require(tags.get(272) and ex.get(42036), "缺少相机或镜头类型")
        require(ex.get(40961) == 1, "只接受标记为 sRGB 的 JPEG")
        info = {
            "source_sha256": source.sha256,
            "camera": camera,
            "orientation": orientation,
            "model": str(tags[272]),
            "lens": str(ex[42036]),
            "icc_present": bool(im.info.get("icc_profile")),
        }
        im.draft("RGB", (im.width // reduction, im.height // reduction))
        img = ImageOps.exif_transpose(im)
        info["size"] = list(img.size)
        info["analysis_K"] = resize_K(camera, img.size).tolist()
        pixels = np.asarray(img)
    source.check()
    return Frame(pixels, info)


def _mask(rgb):
    return (rgb.min(2) > 3) & (rgb.max(2) < 252)


def linear(rgb):
    _, np = cpu()
    require(
        rgb.dtype == np.uint8 and rgb.ndim == 3 and rgb.shape[-1] == 3, "需要 8 位 sRGB"
    )
    v = rgb.astype(np.float32) / 255
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def appearance(rgb):
    """Measure gradients and a low-frequency-removed intensity proxy at three scales."""
    cv, np = cpu()
    require(
        min(rgb.shape[:2]) >= 32 and rgb.shape[0] * rgb.shape[1] <= 4194304,
        "取样过小或过大",
    )
    lin = linear(rgb)
    mask = _mask(rgb)
    require(mask.mean() >= 0.75, "曝光裁剪过多")
    valid = lin[mask]
    y = lin @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    log = np.log(np.maximum(y, 0.003))
    diff = []
    weights = mask.astype(np.float32)
    weighted = log * weights
    for scale in (1.0, 4.0, 12.0):
        smooth = cv.GaussianBlur(weighted, (0, 0), scale) / np.maximum(
            cv.GaussianBlur(weights, (0, 0), scale), 1.0e-6
        )
        diff.append(float(np.std((log - smooth)[mask])))
    residual = np.where(mask, log - smooth, 0.0)
    # Explicit texture proxy. Unit is natural-log luma, not metric relief.
    tint = (lin[:, :, 0] - lin[:, :, 2]) / (lin.sum(2) + 0.01)
    dark = (residual < -0.22) & mask
    warm = (tint > 0.14) & (lin[:, :, 0] > lin[:, :, 1]) & mask
    colors = np.median(rgb[mask], axis=0)
    filled = np.where(mask, log, smooth)
    dx = cv.Sobel(filled, cv.CV_32F, 1, 0)
    dy = cv.Sobel(filled, cv.CV_32F, 0, 1)
    gx, gy = [float(np.mean(g[mask] ** 2)) for g in (dx, dy)]
    cross = float(np.mean(dx[mask] * dy[mask]))
    score = (math.hypot(gx - gy, 2 * cross) / (gx + gy)) if gx + gy > 1e-8 else 0.0
    direction = (
        (math.degrees(0.5 * math.atan2(2 * cross, gx - gy)) + 90) % 180
        if score >= 0.10
        else None
    )
    return {
        "pixels": int(mask.sum()),
        "clipped_pct": 100 * (1 - float(mask.mean())),
        "observed_srgb_hex": "#" + "".join(f"{round(c):02X}" for c in colors),
        "linear_rgb_median": np.median(valid, axis=0).tolist(),
        "luma_p05_p50_p95": np.percentile(y[mask], [5, 50, 95]).tolist(),
        "highpass_std_logY_sigma_1_4_12": diff,
        "orientation_strength": score,
        "texture_axis_deg": direction,
        "review_dark_pct": float(100 * dark.sum() / mask.sum()),
        "review_warm_pct": float(100 * warm.sum() / mask.sum()),
        "basis": "appearance_only",
        "roughness": None,
        "metallic": None,
    }, {"valid": mask, "dark": dark, "warm": warm, "logY_residual": residual}


def extract(frame, rect):
    """Input rectangle always uses post-EXIF, full-size pixel edges [left, top, right, bottom)."""
    size = frame.info["camera"]["display_size"]
    bounds(rect, size)
    box = [
        round(v * frame.info["size"][i % 2] / size[i % 2]) for i, v in enumerate(rect)
    ]
    x, y, u, v = bounds(box, frame.info["size"])
    region = frame.pixels[y:v, x:u]
    data, maps = appearance(region)
    return {**data, "rect": rect, "analyzed_rect": box}, maps


def trace_pitch(points, size):
    """Projected pitch of an operator-traced row, not true pitch on a curved drum."""
    _, np = cpu()
    require(type(points) is list and 4 <= len(points) <= 1024, "需要至少四个同排中心")
    for p in points:
        require(type(p) is list and len(p) == 2, "标点格式错误")
        for side, coord in zip(size, p, strict=True):
            number(coord, 0, side - 1)
    x = np.array(points, np.float64)
    d = x[-1] - x[0]
    length = float(np.linalg.norm(d))
    require(length > 1, "标点不可重合")
    along = (x - x[0]) @ (d / length)
    gaps = np.diff(along)
    require(float(min(gaps)) > 1, "顺序混乱或点位重复")
    perpendicular = np.abs((x - x[0]) @ (np.array([-d[1], d[0]]) / length))
    require(float(max(perpendicular)) < 0.4 * float(np.median(gaps)), "偏离同一行")
    return {
        "pitch_px": gaps.tolist(),
        "median_pitch_px": float(np.median(gaps)),
        "max_cross_px": float(max(perpendicular)),
        "projected_span_px": length,
        "pitch_mm": None,
        "basis": "projected_only",
    }
