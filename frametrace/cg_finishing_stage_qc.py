"""Matched, cold-reference-relative display diagnostics; no exposure auto-correction."""

import math

import numpy as np

from .cg_field import require
from .cg_finishing_stage import GROUPS, loss_mask, motion, reprojection, sample, visible
from .fusion import CUTS, LENGTH, moment, shutter_for

Y = np.array([0.2126, 0.7152, 0.0722])
# Heuristic screening thresholds on 8-bit monitoring proxies. Not linear-light stops.
DARK = 26
MIN_PIXELS = 64


def color(pic):
    require(
        pic.dtype == np.uint8
        and pic.ndim == 3
        and pic.shape[2] == 3
        and min(pic.shape[:2]) >= 4,
        "需 8 位 RGB 监看数据",
    )
    return pic.astype(float)


def edges(y):
    dy, dx = np.gradient(y)
    return np.hypot(dx, dy)


def chroma(actual, control):
    d = actual - control
    return np.linalg.norm(d - (d @ Y)[:, :, None], axis=2)


def guard_mask(mask):
    # Keep only cross-neighbours. Never wrap the frame borders.
    out = np.zeros_like(mask)
    out[1:-1, 1:-1] = (
        mask[1:-1, 1:-1]
        & mask[:-2, 1:-1]
        & mask[2:, 1:-1]
        & mask[1:-1, :-2]
        & mask[1:-1, 2:]
    )
    return out


def texture(y0, y1, r0, r1, mask):
    e0, e1, b0, b1 = map(edges, (y0, y1, r0, r1))
    use = guard_mask(mask) & (b0 >= 6) & (b1 >= 6)
    if use.sum() < MIN_PIXELS:
        return None
    ratio = ((e1[use] + 2) / (e0[use] + 2)) * ((b0[use] + 2) / (b1[use] + 2))
    return float(np.median(ratio))


def band_stats(mask, drift, base):
    result = {}
    for key, low, high in (
        ("shadow", 0, 42),
        ("middle", 42, 180),
        ("bright", 180, 256),
    ):
        band = mask & (base >= low) & (base < high)
        values = drift[band]
        result[key] = {
            "samples": len(values),
            "mean": float(values.mean()) if len(values) else None,
        }
    return result


def measure(mask, previous, current, cold_prev, cold_now):
    require(
        previous.shape == current.shape == cold_prev.shape == cold_now.shape
        and previous.shape[:2] == mask.shape
        and mask.dtype == bool,
        "差分图尺寸不符",
    )
    y0, y1, r0, r1 = [im @ Y for im in (previous, current, cold_prev, cold_now)]
    net = (y1 - y0) - (r1 - r0)
    lost, clipped = loss_mask(y0, y1)
    ref_loss, ref_clip = loss_mask(r0, r1)
    change = chroma(current - previous, cold_now - cold_prev)
    return {
        "net": net,
        "held_black": (y0 <= 8) & (y1 <= 8) & (r0 >= 48) & (r1 >= 48),
        "held_white": (y0 >= 248) & (y1 >= 248) & (r0 <= 207) & (r1 <= 207),
        "chroma": change,
        "reference": r1,
        "lost": lost & ~ref_loss & mask,
        "clipped": clipped & ~ref_clip & mask,
        "current": y1 - y0,
        "control": r1 - r0,
        "visible": mask,
        "texture": texture(y0, y1, r0, r1, mask),
    }


def profile(signals, area):
    select = area & signals["visible"]
    n = int(select.sum())
    out = {"pixels": int(area.sum()), "tracked": n, "status": "insufficient"}
    if n < MIN_PIXELS:
        return out
    v = signals["net"][select]
    out.update(
        status="measured",
        median=float(np.median(v)),
        abs_p95=float(np.percentile(abs(v), 95)),
        mean=float(v.mean()),
        matched_delta=float(signals["current"][select].mean()),
        control_delta=float(signals["control"][select].mean()),
        dark_fraction=float((v <= -DARK).mean()),
        bright_fraction=float((v >= DARK).mean()),
        chroma_p90=float(np.percentile(signals["chroma"][select], 90)),
        lost_fraction=float(signals["lost"][select].mean()),
        clip_fraction=float(signals["clipped"][select].mean()),
        held_black=float(signals["held_black"][select].mean()),
        held_white=float(signals["held_white"][select].mean()),
        bands=band_stats(select, signals["net"], signals["reference"]),
    )
    return out


def flags(row):
    if row["status"] != "measured":
        return ["sparse"]
    tests = {
        "dark": row["dark_fraction"] >= 0.18 and row["median"] <= -12,
        "bright": row["bright_fraction"] >= 0.18 and row["median"] >= 12,
        "crushed": row["lost_fraction"] > 0.12,
        "clipped": row["clip_fraction"] > 0.12,
        "held_black": row["held_black"] > 0.12,
        "held_white": row["held_white"] > 0.12,
        "color": row["chroma_p90"] >= 35,
    }
    return [k for k, v in tests.items() if v]


def tile_grid(signals, cell=10):
    v = signals["net"]
    h, w = v.shape
    require(type(cell) is int and 1 <= cell <= min(w, h), "分区大小无效")

    def total(a):
        return np.add.reduceat(
            np.add.reduceat(a, np.arange(0, h, cell), axis=0),
            np.arange(0, w, cell),
            axis=1,
        )

    ok = signals["visible"]
    n = total(ok)
    bias = total(v * ok) / np.maximum(n, 1)
    keep = (n >= total(np.ones_like(ok)) * 0.45) & (abs(bias) >= DARK)
    return np.where(keep, bias, 0)


def regions(grid, cell, shape):
    h, w = shape
    points = set(zip(*np.nonzero(grid), strict=True))
    out = []
    while points:
        stack = [points.pop()]
        group = []
        while stack:
            y, x = stack.pop()
            group.append((int(y), int(x)))
            for j, i in [(y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)]:
                if (j, i) in points and grid[j, i] * grid[y, x] > 0:
                    points.remove((j, i))
                    stack.append((j, i))
        a, b = zip(*group, strict=True)
        peak = max(sorted(group), key=lambda k: abs(grid[k]))
        out.append(
            {
                "tiles": len(group),
                "box": [
                    min(b) * cell,
                    min(a) * cell,
                    min(w, (max(b) + 1) * cell),
                    min(h, (max(a) + 1) * cell),
                ],
                "peak": float(grid[peak]),
                "center": [
                    min(w - 1, peak[1] * cell + cell // 2),
                    min(h - 1, peak[0] * cell + cell // 2),
                ],
            }
        )
    return sorted(out, key=lambda r: (-r["tiles"], -abs(r["peak"]), r["box"]))


def heat(signals):
    q = np.clip(signals["net"] / 96, -1, 1)
    result = np.empty((*q.shape, 3), np.uint8)
    result[:] = [25, 32, 43]
    for sign, c in ((1, [255, 177, 73]), (-1, [60, 179, 255])):
        alpha = np.clip(q * sign, 0, 1)[..., None]
        result[:] = np.rint(result * (1 - alpha) + alpha * np.array(c))
    result[~signals["visible"]] = [86, 85, 94]
    return result


def diagnose(frames, layers, current, reference):
    first, second = layers
    require(
        len({im.shape for im in (*current, *reference)}) == 1
        and first.depth.shape == second.depth.shape == current[0].shape[:2],
        "两侧画幅不一致",
    )
    uv = reprojection(*frames, second)
    mask = visible(first, second, uv)
    p, q = map(color, current)
    c, d = map(color, reference)
    aligned = sample(p, uv)
    signals = measure(mask, aligned, q, sample(c, uv), d)
    by_group = {}
    for i, k in enumerate(GROUPS):
        part = second.labels == i
        row = profile(signals, part)
        row.update(flags=flags(row), motion=motion(uv, part & mask))
        by_group[k] = row
    patch = regions(tile_grid(signals), 10, mask.shape)
    return (
        {
            "pair": [f["frame"] for f in frames],
            "camera": frames[0]["view"],
            "coverage": float(mask.mean()),
            "groups": by_group,
            "patches": patch[:15],
            "patch_count": len(patch),
            "texture_ratio": signals["texture"],
            "motion": motion(uv, mask),
            "visible_groups": int(
                sum(r["tracked"] >= MIN_PIXELS for r in by_group.values())
            ),
        },
        heat(signals),
        np.where(mask[..., None], np.rint(aligned), 0).astype("u1"),
    )


def decision(data):
    if data["coverage"] < 0.55 or not data["visible_groups"]:
        return "unresolved"
    if any(set(row["flags"]) - {"sparse"} for row in data["groups"].values()) or any(
        p["tiles"] >= 4 for p in data["patches"]
    ):
        return "inspect"
    if data["texture_ratio"] is not None and not 0.58 < data["texture_ratio"] < 1.85:
        return "inspect"
    return "no_trigger"


def windows(end):
    require(type(end) is int and 0 < end <= LENGTH, "已渲长度异常")
    return [
        {
            "cut": c,
            "before": [c - 2, c - 1],
            "after": [c, c + 1],
            "ready": [c - 1 <= end, c + 1 <= end],
        }
        for c in CUTS[1:]
    ]


def attempts(pair):
    a, b = pair
    require(
        type(a) is int
        and type(b) is int
        and b == a + 1
        and moment(a)[0] == moment(b)[0],
        "复验不得跨镜",
    )
    # Always keep a neighbour for verification. Never start a render here.
    return [
        {"frame": f, "shutter": shutter_for(f), "persistent": False, "isolated": True}
        for f in pair
    ]


def plan(rows):
    work = []
    seen = set()
    for r in rows:
        key = tuple(r["pair"])
        require(key not in seen, "重复窗口")
        seen.add(key)
        verdict = decision(r)
        if verdict == "no_trigger":
            continue
        work.append(
            {
                "pair": r["pair"],
                "state": verdict,
                "probe": attempts(key) if verdict == "inspect" else [],
                "reason": "review_before_pickup"
                if verdict == "inspect"
                else "insufficient_geometry",
            }
        )
    return work


def cost(work, logs):
    chosen = {f["frame"] for w in work for f in w["probe"]}
    times = [logs[f]["seconds"] for f in sorted(chosen)]
    require(all(math.isfinite(t) and t > 0 for t in times), "无效渲染耗时")
    return {
        "frames": sorted(chosen),
        "prior_gpu_seconds": sum(times),
        "scheduled": False,
    }


def compare(original, revision):
    require(
        original["pair"] == revision["pair"]
        and original["camera"] == revision["camera"],
        "补帧编号不符",
    )
    lost = [
        k
        for k, row in original["groups"].items()
        if row["status"] == "measured"
        and revision["groups"][k]["tracked"] < max(MIN_PIXELS, 0.95 * row["tracked"])
    ]
    verdict = decision(revision)
    return {
        "lost": lost,
        "status": "hold" if lost or verdict != "no_trigger" else "manual_review",
        "signed_off": False,
        "replace": False,
    }
