"""Screen-space motion review from archived RGB24 proxies. Never infer shaft speed."""

import cmath
import math
from statistics import fmean, median

from PIL import Image

from .cg_field import number, require
from .cg_field_motion import (
    HEIGHT,
    WIDTH,
    _centroid,
    _red,
    _tracking_box,
    cadence,
    timings,
)

RADIUS = 64
SEARCH = 26
FRAME_BYTES = WIDTH * HEIGHT * 3


def _centered(values):
    m = fmean(values)
    out = [v - m for v in values]
    return out, math.hypot(*out)


def correlation(strip, t, step):
    """Follow vertical red/green contrast by normalized correlation at a fixed frame lag."""
    speeds = []
    for i, (a, b) in enumerate(zip(strip[:-step], strip[step:], strict=True)):
        ref, norm = _centered(a[SEARCH:-SEARCH])
        if norm < 1:
            continue
        scores = []
        for j in range(2 * SEARCH + 1):
            window, n = _centered(b[j : j + len(ref)])
            scores.append(
                sum(x * y for x, y in zip(ref, window, strict=True)) / (norm * n)
                if n >= 1
                else -1.0
            )
        best = max(scores)
        j = scores.index(best)
        if (
            best < 0.8
            or j in (0, 2 * SEARCH)
            or any(x >= best - 0.01 and abs(k - j) > 3 for k, x in enumerate(scores))
        ):
            continue
        denom = scores[j - 1] + scores[j + 1] - 2 * best
        if denom >= -1e-8:
            continue
        delta = (scores[j - 1] - scores[j + 1]) / (2 * denom)
        speeds.append((j - SEARCH + delta) / (t[i + step] - t[i]))
    require(len(speeds) >= 0.8 * (len(t) - step), "位移证据不足或峰值有歧义")
    speeds.sort()
    return {
        "step": step,
        "valid_pairs": len(speeds),
        "total_pairs": len(t) - step,
        "median_px_s": round(median(speeds), 3),
        "p10_px_s": round(speeds[round(0.1 * (len(speeds) - 1))], 3),
        "p90_px_s": round(speeds[round(0.9 * (len(speeds) - 1))], 3),
    }


def phase(strip, t, f):
    """Weighted fit of phase vs row at the previous observation's apparent frequency."""
    phasors = [
        (0.5 - 0.5 * math.cos(math.tau * i / (len(t) - 1)))
        * cmath.exp(-1j * math.tau * f * s)
        for i, s in enumerate(t)
    ]
    angles = []
    weights = []
    for column in zip(*strip, strict=True):
        centered, _ = _centered(column)
        c = sum(a * b for a, b in zip(phasors, centered, strict=True))
        angle = cmath.phase(c)
        if angles:
            angle = angles[-1] + math.remainder(angle - angles[-1], math.tau)
        angles.append(angle)
        weights.append(abs(c) ** 2)
    require(sum(weights) > 1, "缺少可跟踪的周期特征")
    rows = list(range(len(angles)))

    def mean(arr):
        return fmean(arr, weights)

    x = mean(rows)
    y = mean(angles)
    var = mean([(r - x) ** 2 for r in rows])
    require(var > 100, "有效特征分布过窄")
    k = mean([(r - x) * (v - y) for r, v in enumerate(angles)]) / var
    residual = math.sqrt(
        mean([(v - y - k * (r - x)) ** 2 for r, v in enumerate(angles)])
    )
    require(abs(k) > 0.001 and residual < 0.45, "相位不支持稳定运动")
    return {"px_s": round(-math.tau * f / k, 3), "rms_rad": round(residual, 4)}


def lane(strip, t, f):
    n = len(strip) // 2
    segments = [
        phase(strip[s], t[s], f) for s in (slice(None), slice(None, n), slice(n, None))
    ]
    estimates = [correlation(strip, t, step) for step in (1, 2)]
    v = segments[0]["px_s"]
    require(
        abs(v) > 1
        and all(abs(p["px_s"] / v - 1) < 0.15 for p in segments)
        and all(
            abs(c["median_px_s"] / v - 1) < 0.15
            and c["p10_px_s"] * v > 0
            and c["p90_px_s"] * v > 0
            for c in estimates
        ),
        "分段相位与逐帧位移不符",
    )
    return {"phase": segments[0], "halves": segments[1:], "correlations": estimates}


def _strip(im, cx, cy):
    require(4 <= cx < WIDTH - 4 and RADIUS <= cy < HEIGHT - RADIUS, "稳定取样带越界")
    raw = im.crop((cx - 4, cy - RADIUS, cx + 5, cy + RADIUS + 1)).tobytes()
    rows = []
    for j in range(0, len(raw), 27):
        rows.append((sum(raw[j : j + 27 : 3]) - sum(raw[j + 1 : j + 27 : 3])) / 9)
    return rows


def measure(raw, prior):
    d = prior["tracking"]
    t = timings(d["pts"], d["time_base"])
    require(d["times_s"] == t and cadence(d) == prior, "报告时基或节拍不一致")
    require(
        len(raw) == FRAME_BYTES * len(t) and len(t) == len(d["centers"]), "帧数不符"
    )
    _tracking_box(d["box"])
    number(d["dark_below"], 1, 254)
    offsets = d["offsets"]
    require(
        len(offsets) == 2
        and all(len(o) == 2 and all(type(v) is int for v in o) for o in offsets)
        and offsets[0][0] < -8
        and offsets[1][0] > 8,
        "需要左右两条取样带",
    )
    bands = {o[0] + shift: [] for o in offsets for shift in (-4, 0, 4)}
    for i in range(len(t)):
        im = Image.frombytes(
            "RGB", (WIDTH, HEIGHT), raw[i * FRAME_BYTES : (i + 1) * FRAME_BYTES]
        )
        c = _centroid(im, d["box"], d["dark_below"])
        require(
            list(c) == d["centers"][i]
            and all(
                _red(im, c, o) == d["signals"][j][i] for j, o in enumerate(offsets)
            ),
            "缓存与历史跟踪信号不一致",
        )
        for x, strip in bands.items():
            strip.append(_strip(im, c[0] + x, c[1]))
    views = []
    for dx, _ in offsets:
        checks = [
            {"dx": dx + s, **lane(bands[dx + s], t, prior["apparent_hz"])}
            for s in (-4, 0, 4)
        ]
        v = checks[1]["phase"]["px_s"]
        require(
            all(abs(row["phase"]["px_s"] / v - 1) < 0.15 for row in checks),
            "邻带位移不稳定",
        )
        views.append({"dx": dx, "probes": checks})
    left, right = (v["probes"][1]["phase"]["px_s"] for v in views)
    require(left * right < 0, "双侧同向，需排查相机运动")
    return {
        "scope": "cached_screen_motion_only",
        "frame_count": len(t),
        "center_matches": len(t),
        "contrast_matches": 2 * len(t),
        "sample_span_s": t[-1] - t[0],
        "resolution": [WIDTH, HEIGHT],
        "apparent_hz": prior["apparent_hz"],
        "positive": "screen_down",
        "motion": "left_down_right_up" if left > 0 else "left_up_right_down",
        "bands": views,
        "original_reverified": False,
        "rpm": None,
        "simulation_updates": [],
        "independent_acceptance": False,
    }, bands
