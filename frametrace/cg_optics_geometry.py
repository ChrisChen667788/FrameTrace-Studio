"""CPU two-view diagnostics and chessboard calibration with a held-out view."""

import math

from .cg_field import number, require
from .cg_optics import bounds, cpu


def features(frame, area=None):
    cv, np = cpu()
    g = cv.cvtColor(frame.pixels, cv.COLOR_RGB2GRAY)
    mask = None
    if area is not None:
        x, y, u, v = bounds(area, frame.info["size"])
        mask = np.zeros_like(g)
        mask[y:v, x:u] = 255
    key, desc = cv.SIFT_create(
        nfeatures=4000, contrastThreshold=0.012
    ).detectAndCompute(g, mask)
    require(len(key) >= 24 and desc is not None, "特征不足，请换视角或补纹理")
    return np.array([p.pt for p in key], np.float64), desc


def correspond(first, second):
    cv, np = cpu()
    bf = cv.BFMatcher(cv.NORM_L2)

    def one(a, b):
        return {
            (u.queryIdx, u.trainIdx)
            for u, v in bf.knnMatch(a, b, k=2)
            if u.distance < 0.73 * v.distance
        }

    ka, da = first
    kb, db = second
    match = sorted(one(da, db) & {(v, u) for u, v in one(db, da)})
    require(len(match) >= 24, "双向特征匹配不足")
    a, b = zip(*match, strict=True)
    return ka[np.array(a)], kb[np.array(b)]


def spread(points, size):
    cv, np = cpu()
    return cv.contourArea(cv.convexHull(points.astype(np.float32))) / math.prod(size)


def plane(a, b, size):
    """Reserve a deterministic 20% subset for a forward and reverse fit check."""
    cv, np = cpu()
    require(
        a.shape == b.shape and a.ndim == 2 and a.shape[1] == 2 and len(a) >= 24,
        "无效匹配",
    )
    require(np.isfinite(a).all() and np.isfinite(b).all(), "非有限点")
    valid = np.arange(len(a)) % 5 != 0
    h, mask = cv.findHomography(a[valid], b[valid], cv.RANSAC, 2.0)
    require(
        h is not None
        and mask is not None
        and np.isfinite(h).all()
        and np.linalg.cond(h) < 1e8
        and abs(h[2, 2]) > 1e-9,
        "平面估计退化",
    )
    inliers = mask.ravel() > 0
    require(sum(inliers) >= 16 and inliers.mean() >= 0.45, "配准内点不足")
    coverage = min(spread(points[valid][inliers], size) for points in (a, b))
    require(coverage >= 0.01, "匹配点过度集中")
    x, y = a[~valid], b[~valid]

    def error(q, r, transform):
        p = cv.perspectiveTransform(q[:, None, :], transform)[:, 0]
        return np.linalg.norm(p - r, axis=1)

    e = np.maximum(error(x, y, h), error(y, x, np.linalg.inv(h)))
    require(np.isfinite(e).all() and np.median(e) < 3.0, "留出点配准错误")
    return {
        "homography": h.tolist(),
        "matches": len(a),
        "fit_inliers": int(inliers.sum()),
        "fit_count": len(inliers),
        "hull_fraction": coverage,
        "holdout_count": len(e),
        "holdout_median_px": float(np.median(e)),
        "holdout_p90_px": float(np.percentile(e, 90)),
        "holdout_in_3px": int((e <= 3).sum()),
    }


def assess_alignment(a, b, warp, box):
    """Warp image B to A on the declared static ROI only; changed ≠ definitively occluded."""
    cv, np = cpu()
    require(a.shape == b.shape and a.ndim == 3 and a.shape[-1] == 3, "配准尺寸不符")
    x, y, u, v = bounds(box, (a.shape[1], a.shape[0]))
    h = np.asarray(warp, np.float64)
    require(
        h.shape == (3, 3) and np.isfinite(h).all() and np.linalg.cond(h) < 1e8,
        "单应矩阵无效",
    )
    r = h @ np.array([[1.0, 0, x], [0, 1.0, y], [0, 0, 1.0]])

    def project(img):
        return cv.warpPerspective(
            img, r, (u - x, v - y), flags=cv.INTER_LINEAR | cv.WARP_INVERSE_MAP
        )

    keep = project(np.full(a.shape[:2], 255, np.uint8)) == 255
    left = a[y:v, x:u]
    right = project(b)
    for region in (left, right):
        keep &= (region.min(2) > 3) & (region.max(2) < 252)
    require(keep.mean() > 0.65, "共同可见面积不足")

    def logY(img):
        return np.log(cv.cvtColor(img, cv.COLOR_RGB2GRAY).astype(np.float32) + 1.0)

    err = logY(left) - logY(right)
    bias = np.median(err[keep])
    error = np.abs(err - bias)
    return {
        "roi": box,
        "valid_pct": float(keep.mean() * 100),
        "log_code_bias": float(bias),
        "median_abs_log_error": float(np.median(error[keep])),
        "change_candidate_pct": float((error[keep] > 0.16).mean() * 100),
        "basis": "local_change_not_occlusion_proof",
    }, {"changed": (error > 0.16) & keep, "valid": keep}


def stereo(a, b, k, size):
    """Unscaled positive-depth points and a strict parallax gate. No metric export."""
    cv, np = cpu()
    k = np.asarray(k, np.float64)
    require(
        k.shape == (3, 3)
        and np.isfinite(k).all()
        and min(k[0, 0], k[1, 1]) > 0
        and np.allclose(k[2], [0, 0, 1])
        and abs(np.linalg.det(k)) > 1e-9,
        "内参无效",
    )
    require(
        a.shape == b.shape
        and len(a) >= 24
        and a.shape[1:] == (2,)
        and np.isfinite(a).all()
        and np.isfinite(b).all(),
        "立体点对无效",
    )
    e, mask = cv.findEssentialMat(a, b, k, method=cv.RANSAC, prob=0.999, threshold=1.25)
    result = {
        "basis": "unscaled_exif_prior",
        "metres_per_unit": None,
        "eligible": False,
    }
    if e is None or e.shape != (3, 3) or mask is None or mask.sum() < 24:
        return result | {"reason": "weak_epipolar_support"}
    result["epipolar_inliers"] = int((mask > 0).sum())
    n, r, t, support = cv.recoverPose(e, a, b, k, mask=mask)
    result["cheirality_inliers"] = int(n)
    if n < 24 or n < result["epipolar_inliers"] * 0.60:
        return result | {"reason": "weak_pose_or_short_baseline"}
    a, b = [pts[support.ravel() > 0] for pts in (a, b)]
    p = k @ np.c_[np.eye(3), np.zeros(3)]
    q = k @ np.c_[r, t]
    homogeneous = cv.triangulatePoints(p, q, a.T, b.T).T
    keep = np.isfinite(homogeneous).all(axis=1) & (np.abs(homogeneous[:, 3]) > 1e-8)
    x = homogeneous[keep, :3] / homogeneous[keep, 3, None]
    other = x @ r.T + t.T

    def err(x, y):
        image = x @ k.T
        return np.linalg.norm(image[:, :2] / image[:, 2:] - y[keep], axis=1)

    delta = np.maximum(err(x, a), err(other, b))
    camera2 = (-r.T @ t).ravel()
    vec = x - camera2
    angle = np.degrees(
        np.arctan2(np.linalg.norm(np.cross(x, vec), axis=1), (x * vec).sum(axis=1))
    )
    good = (delta < 1.5) & (angle >= 1.0) & (x[:, 2] > 0) & (other[:, 2] > 0)
    result["parallax_inliers"] = int(good.sum())
    if int(good.sum()) < 24 or good.mean() < 0.6 or spread(a[keep][good], size) < 0.05:
        return result | {"reason": "insufficient_parallax_or_coverage"}
    return result | {
        "eligible": True,
        "median_angle_deg": float(np.median(angle[good])),
        "median_error_px": float(np.median(delta[good])),
        "points_unit_baseline": x[good].tolist(),
    }


def pair(left, right, static_roi):
    cv, np = cpu()
    cv.setRNGSeed(7)
    a, b = left.info, right.info
    require(a["source_sha256"] != b["source_sha256"], "重复照片不能作为第二视角")
    require(
        all(
            a[key] == b[key]
            for key in ("model", "lens", "size", "orientation", "analysis_K")
        ),
        "相机、方向、分辨率或镜头不同",
    )
    size = a["size"]
    x, y = correspond(features(left), features(right))
    bounds(static_roi, size)
    try:
        h = plane(x, y, size)
    except ValueError:
        # Large-baseline 3D scenes are frequently incompatible with one homography.
        # Do not substitute a fabricated planar change mask for stereo evidence.
        pose = stereo(x, y, np.array(a["analysis_K"]), size)
        if not pose["eligible"]:
            raise
        h = {"matches": len(x), "holdout_p90_px": None}
        stats, maps = None, {}
    else:
        stats, maps = assess_alignment(
            left.pixels, right.pixels, h["homography"], static_roi
        )
        pose = stereo(x, y, np.array(a["analysis_K"]), size)
    result = {
        "first": a["source_sha256"],
        "second": b["source_sha256"],
        "analysis_size": size,
        "plane": h,
        "alignment": stats,
        "pose": pose,
    }
    return result, maps


def board_points(frame, pattern):
    cv, np = cpu()
    require(
        len(pattern) == 2 and all(type(n) is int and 4 <= n <= 24 for n in pattern),
        "棋盘内角数量越界",
    )
    gray = cv.cvtColor(frame.pixels, cv.COLOR_RGB2GRAY)
    ok, pts = cv.findChessboardCornersSB(
        gray, tuple(pattern), flags=cv.CALIB_CB_NORMALIZE_IMAGE
    )
    require(ok and pts is not None, "棋盘格未完整检出")
    return np.asarray(pts, np.float32).reshape(-1, 2)


def calibrate(size, pattern, square_mm, views, limit_px=0.8):
    """Fit a 4-coefficient Brown model. Reserve the final pose for a blind reprojection."""
    cv, np = cpu()
    require(
        len(pattern) == 2 and all(type(n) is int and 4 <= n <= 24 for n in pattern),
        "内角数无效",
    )
    require(
        len(size) == 2 and all(type(n) is int and 128 <= n <= 16384 for n in size),
        "标定图幅无效",
    )
    square = number(square_mm, 0.5, 1000)
    limit = number(limit_px, 0.05, 3.0)
    require(8 <= len(views) <= 64, "至少需要七个训练视角和一个留出视角")
    board = np.zeros((math.prod(pattern), 3), np.float32)
    board[:, :2] = np.mgrid[: pattern[0], : pattern[1]].T.reshape(-1, 2) * square
    points = [np.asarray(p, np.float32) for p in views]
    for i, p in enumerate(points):
        require(
            p.shape == (len(board), 2)
            and np.isfinite(p).all()
            and (p >= 0).all()
            and (p < size).all(),
            "棋盘角点越界或不完整",
        )
        require(spread(p, size) >= 0.02, "棋盘投影太小")
        for prev in points[:i]:
            require(
                min(
                    float(np.linalg.norm(p - q, axis=1).mean())
                    for q in (prev, prev[::-1])
                )
                > 2.0,
                "请排除重复视角",
            )
    hull = spread(np.vstack(points[:-1]), size)
    require(hull >= 0.30, "训练角点覆盖不足")
    rms, k, d, rvecs, tvecs = cv.calibrateCamera(
        [board] * (len(views) - 1),
        points[:-1],
        tuple(size),
        None,
        None,
        flags=cv.CALIB_FIX_K3,
    )
    require(
        math.isfinite(rms)
        and np.isfinite(k).all()
        and np.isfinite(d).all()
        and 0.8 < k[0, 0] / k[1, 1] < 1.25
        and min(k[0, 0], k[1, 1]) > 0.15 * size[0]
        and max(k[0, 0], k[1, 1]) < 10 * size[0]
        and abs(k[0, 2] / size[0] - 0.5) < 0.2
        and abs(k[1, 2] / size[1] - 0.5) < 0.2,
        "光学拟合退化",
    )
    normals = np.array([cv.Rodrigues(r)[0][:, 2] for r in rvecs])
    require(min(np.ptp(normals[:, :2], axis=0)) > 0.15, "倾角变化不足")
    last = points[-1]
    # Hold out half the check image's observations even from its pose fit.
    ii = np.arange(len(board))
    train = ((ii % pattern[0] + ii // pattern[0]) % 2) == 0
    ok, r, t = cv.solvePnP(board[train], last[train], k, d)
    require(ok and t[2, 0] > 0, "留出视角无法求姿")

    def projection(obj, cam, trans, ground):
        px = cv.projectPoints(obj, cam, trans, k, d)[0].reshape(-1, 2)
        return np.linalg.norm(px - ground, axis=1)

    errors = projection(board[~train], r, t, last[~train])
    per_view = [
        float(np.sqrt(np.mean(projection(board, rv, tv, pt) ** 2)))
        for rv, tv, pt in zip(rvecs, tvecs, points[:-1], strict=True)
    ]
    p95 = float(np.percentile(errors, 95))
    require(
        math.isfinite(p95) and all(math.isfinite(v) for v in per_view), "重投影失败"
    )
    return {
        "model": "brown_k1_k2_p1_p2",
        "size": list(size),
        "K": k.tolist(),
        "distortion": d.ravel().tolist(),
        "board_mm": square,
        "pattern": list(pattern),
        "coverage_fraction": hull,
        "rms_px": rms,
        "views_rms_px": per_view,
        "holdout_p95_px": p95,
        "holdout_count": int((~train).sum()),
        "limit_px": limit,
        "within_limit": bool(max(p95, rms, *per_view) <= limit),
        "signed_off": False,
    }


def optics_grid(fit, width=65, height=37):
    """Export inverse-warp lookup coordinates in analysis pixels after a held-out pass.

    Each ideal camera grid node maps to a measured, distorted pixel to sample.
    The report contains no Blender scene or automatic camera update.
    """
    cv, np = cpu()
    require(
        fit["within_limit"] is True and fit["model"] == "brown_k1_k2_p1_p2",
        "超差或镜头模型不受支持",
    )
    require(
        all(type(n) is int and 3 <= n <= 257 for n in (width, height)), "网格尺寸无效"
    )
    w, h = fit["size"]
    camera = np.array(fit["K"], np.float64)
    distortion = np.array(fit["distortion"], np.float64)
    x, y = np.meshgrid(np.linspace(0, w - 1, width), np.linspace(0, h - 1, height))
    ideal = np.stack([x, y], axis=-1)
    rays = np.c_[ideal.reshape(-1, 2), np.ones(x.size)] @ np.linalg.inv(camera).T
    projected = cv.projectPoints(rays, np.zeros(3), np.zeros(3), camera, distortion)[
        0
    ].reshape(height, width, 2)
    du = projected[:-1, 1:] - projected[:-1, :-1]
    dv = projected[1:, :-1] - projected[:-1, :-1]
    jac = du[:, :, 0] * dv[:, :, 1] - du[:, :, 1] * dv[:, :, 0]
    require(np.isfinite(projected).all() and np.all(jac > 0), "镜头映射出现局部折叠")
    reversed_px = cv.undistortPoints(
        projected.reshape(-1, 1, 2), camera, distortion, P=camera
    )
    error = np.linalg.norm(reversed_px.reshape(ideal.shape) - ideal, axis=2)
    require(float(error.max()) <= 0.1, "反投影校验未通过")
    valid = ((projected >= 0) & (projected <= [w - 1, h - 1])).all(axis=-1)
    return {
        "sample_px": projected,
        "ideal_px": ideal,
        "inside": valid,
        "round_trip_error_px": error,
    }
