"""Visible through-hole and outer contour measurements on shaded, calibrated RGBA renders."""

import math

from ..production import need, real
from .datum_review import AXES


def _screen(point, basis, width, height, scale):
    return [
        (size - 1) / 2 + (1 if k > 0 else -1) * scale * point[abs(k) - 1]
        for size, k in zip((width, height), basis, strict=True)
    ]


def _feature(alpha, center, radius, tolerance, scale):
    import numpy as np

    x, y = center
    margin = radius + max(4 * tolerance, scale * 3)
    l, t = math.floor(x - margin), math.floor(y - margin)
    r, b = math.ceil(x + margin) + 1, math.ceil(y + margin) + 1
    result = {
        "expected_center_px": center,
        "diameter_px": radius * 2,
        "roi": [l, t, r, b],
    }
    if radius < 6 or not (
        0 <= l < r <= alpha.shape[1] and 0 <= t < b <= alpha.shape[0]
    ):
        return result | {"status": "insufficient_resolution"}
    free = 1 - alpha[t:b, l:r]
    # A transparent region connected to an ROI boundary has no measurable full aperture.
    if max(free[0].max(), free[-1].max(), free[:, 0].max(), free[:, -1].max()) > 0.5:
        return result | {"status": "truncated"}
    area = float(free.sum())
    ratio = area / (math.pi * radius * radius)
    result["visible_area_ratio"] = ratio
    if ratio < 0.88 or ratio > 1.12:
        return result | {
            "status": "occluded_or_missing" if ratio < 0.88 else "unexpected_opening"
        }
    ys, xs = np.ogrid[t:b, l:r]
    cx = float((xs * free).sum()) / area
    cy = float((ys * free).sum()) / area
    dist2 = (xs - cx) ** 2 + (ys - cy) ** 2
    # Reject split apertures, notches and offset arcs before treating a centroid as a hole centre.
    outliers = np.count_nonzero(
        ((dist2 < (radius - 1.5) ** 2) & (free < 0.5))
        | ((dist2 > (radius + 1.5) ** 2) & (free > 0.5))
    )
    if outliers:
        return result | {
            "status": "partial_or_distorted",
            "shape_outliers": int(outliers),
        }
    shift = math.hypot(cx - x, cy - y)
    return result | {
        "status": "displaced" if shift > tolerance else "visible",
        "center_px": [cx, cy],
        "offset_px": shift,
        "shift_image_mm": [(cx - x) / scale, (cy - y) / scale],
        "equivalent_diameter_mm": 2 * math.sqrt(area / math.pi) / scale,
    }


def measure(alpha, view, bounds, holes, px_per_mm, tolerance_px=1.5):
    """Object-only alpha on a transparent background. No feature is inferred through a cover."""
    import numpy as np

    need(
        view in AXES
        and type(alpha) is np.ndarray
        and alpha.ndim == 2
        and alpha.dtype == np.uint8,
        "需要六视图方向及八位透明通道",
    )
    h, w = alpha.shape
    need(32 <= w <= 4096 and 32 <= h <= 4096 and w * h <= 9_000_000, "审片尺寸超限")
    scale = real(px_per_mm, 0.001, 1000)
    tol = real(tolerance_px, 0.5, 8)
    need(
        len(bounds) == 6
        and all(real(bounds[i]) < real(bounds[i + 3]) for i in range(3)),
        "无效实体边界",
    )
    need(
        1 <= len(holes) <= 32 and len({f["id"] for f in holes}) == len(holes),
        "需要可区分的完整通孔",
    )
    basis = AXES[view]
    corners = [_screen(pt, basis, w, h, scale) for pt in (bounds[:3], bounds[3:])]
    x, y = zip(*corners, strict=True)
    expected = [min(x), min(y), max(x), max(y)]
    l, t, r, b = expected
    need(1 <= l < r <= w - 2 and 1 <= t < b <= h - 2, "预计轮廓超出画面")
    binary = alpha >= 128
    rows, cols = np.flatnonzero(binary.any(axis=1)), np.flatnonzero(binary.any(axis=0))
    need(len(cols) > 0, "没有可见实体")
    measured = [
        int(cols[0]) - 0.5,
        int(rows[0]) - 0.5,
        int(cols[-1]) + 0.5,
        int(rows[-1]) + 0.5,
    ]
    delta = [a - b for a, b in zip(measured, expected, strict=True)]
    pixels = alpha.astype("f") / 255
    yy, xx = np.ogrid[:h, :w]
    solid = (xx >= l + tol) & (xx <= r - tol) & (yy >= t + tol) & (yy <= b - tol)
    clear = (xx < l - tol) | (xx > r + tol) | (yy < t - tol) | (yy > b + tol)
    features = []
    for f in holes:
        need(
            f["internal"]
            and abs(f["z"] - bounds[2]) < 1e-5
            and abs(f["depth"] - bounds[5] + bounds[2]) < 1e-5
            and abs(f["tilt"]) < 1e-8,
            "仅支持 Z 轴直通孔",
        )
        if view not in ("top", "bottom"):
            features.append({"id": f["id"], "status": "edge_on"})
            continue
        center = _screen([real(f["x"]), real(f["y"]), 0], basis, w, h, scale)
        radius = real(f["d"], 1e-6, 1e6) * scale / 2
        feature = _feature(pixels, center, radius, tol, scale)
        features.append({"id": f["id"], **feature})
        dist = (xx - center[0]) ** 2 + (yy - center[1]) ** 2
        solid &= dist > (radius + tol) ** 2
        clear |= dist < max(0, radius - tol) ** 2
    missing = int(np.count_nonzero(solid & ~binary))
    added = int(np.count_nonzero(clear & binary))
    reasons = []
    if max(map(abs, delta)) > tol:
        reasons.append("outer_contour")
    if missing or added:
        reasons.append("unexpected_coverage")
    if any(r["status"] not in ("visible", "edge_on") for r in features):
        reasons.append("aperture")
    return {
        "view": view,
        "px_per_mm": scale,
        "size": [w, h],
        "tolerance_px": tol,
        "observed_bounds_px": measured,
        "expected_bounds_px": expected,
        "edge_delta_px": delta,
        "missing_pixels": missing,
        "unexpected_pixels": added,
        "features": features,
        "reasons": reasons,
        "state": "blocked" if reasons else "review",
        "handedness_verified": False,
        "manufacturing_approved": False,
        "independent_acceptance": False,
    }


def read_frame(path, view, bounds, holes, scale, tolerance=1.5):
    import numpy as np
    from PIL import Image

    from ..fusion import sha

    need(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_size <= 48 * 1024 * 1024,
        "无效渲染帧",
    )
    pin = sha(path)
    with Image.open(path, formats=["PNG"]) as im:
        need(
            im.mode == "RGBA"
            and im.width * im.height <= 9_000_000
            and im.n_frames == 1,
            "需带透明底的单帧实体渲染",
        )
        alpha = np.array(im.getchannel("A"))
    need(sha(path) == pin, "读取期间原图改变")
    return measure(alpha, view, bounds, holes, scale, tolerance) | {"png_sha256": pin}
