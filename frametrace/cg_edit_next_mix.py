"""Camera and sound curves, caption timing, selective re-render and reconciliation."""

import html
import itertools
from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from math import cos, isfinite, pi, sin
from unicodedata import combining, east_asian_width

from .advisor.cases_core import integer, need, sha, text
from .cg_edit_next import handles, ledger, position, rate, rational, signature, step
from .power_review.common import sha256


def dissolve(p, left, right, length):
    length = integer(length, 2, 10000)
    a = length // 2
    b = length - a
    cut = left["stop"]
    need(
        left["track"] == right["track"]
        and cut == right["start"]
        and cut - left["start"] >= a
        and right["stop"] - cut >= b,
        "转场缺少连续镜头",
    )
    tail = handles(p, left)[1]
    head = handles(p, right)[0]
    need((head is None or head >= a) and (tail is None or tail >= b), "转场越过余量")
    return [
        {
            "frame": i,
            "source_a": str(position(p, left, i)),
            "source_b": str(position(p, right, i)),
            "blend": (i - cut + a) / (length - 1),
        }
        for i in range(cut - a, cut + b)
    ]


def _curve(keys):
    need(len(keys) >= 2, "缺少关键帧")
    for t, value in keys:
        integer(t)
        need(
            type(value) in (int, float) and isfinite(value) and abs(value) <= 1e10,
            "无效关键帧",
        )
    gaps = [b[0] - a[0] for a, b in itertools.pairwise(keys)]
    need(min(gaps) > 0, "关键帧错序")
    return gaps


def smooth(keys, frames):
    """Bounded monotone Hermite interpolation, stop at extrema."""
    gaps = _curve(keys)
    secants = [(b[1] - a[1]) / gap for a, b, gap in zip(keys, keys[1:], gaps)]
    slopes = (
        [secants[0]]
        + [
            2 * a * b / (a + b) if a * b > 0 else 0
            for a, b in itertools.pairwise(secants)
        ]
        + [secants[-1]]
    )
    edges = [a for a, b in keys]
    result = []
    for t in frames:
        integer(t, edges[0], edges[-1])
        i = min(len(gaps) - 1, bisect_right(edges, t) - 1)
        q = (t - edges[i]) / gaps[i]
        result.append(
            (1 - q) ** 2 * ((1 + 2 * q) * keys[i][1] + q * gaps[i] * slopes[i])
            + q * q * ((3 - 2 * q) * keys[i + 1][1] - (1 - q) * gaps[i] * slopes[i + 1])
        )
    return result


def focus(keys_by_cut):
    """Interpolate in diopters and reset at the first frame of each shot."""
    result = []
    for keys in keys_by_cut:
        _curve(keys)
        need(
            all(v > 0 for t, v in keys) and keys[0][0] == len(result),
            "焦点非正或切点不连续",
        )
        result.extend(
            1 / d
            for d in smooth(
                [(t, 1 / v) for t, v in keys], range(keys[0][0], keys[-1][0] + 1)
            )
        )
    need(result, "没有焦点数据")
    return result


def ramp(start, keys, count):
    """Integrate a linear velocity ramp analytically, including reverse and holds."""
    x = rational(start)
    integer(count, 1)
    _curve(keys)
    need(keys[-1][0] - keys[0][0] <= 1000000 and 0 <= x < count, "速度曲线越界")
    out = [str(x)]
    for (t, a), (u, b) in itertools.pairwise(keys):
        a, b = rational(a), rational(b)
        slope = (b - a) / (u - t)
        for i in range(1, u - t + 1):
            sample = x + i * a + slope * i * i / 2
            need(0 <= sample < count, "变速越过源")
            out.append(str(sample))
        x = sample
    return out


def sample(t, fps, hz=48000):
    x = integer(t) * integer(hz, 8000, 192000) / rate(fps)
    return (2 * x.numerator + x.denominator) // (2 * x.denominator)


def cue_map(p, track="A1"):
    rows = ledger(p)[track]
    out = {}
    for c in rows:
        n = sample(c["start"], p["fps"])
        m = sample(c["stop"], p["fps"])
        need(
            step(p, c) == 1 and rational(c["src"]).denominator == 1,
            "配音不允许隐式拉伸",
        )
        origin = sample(int(rational(c["src"])), p["fps"])
        out[c["id"]] = (n, m, origin)
    return out


def zero_cross(samples, at, radius):
    integer(at, 1, len(samples) - 1)
    integer(radius)
    choices = [
        (abs(i - at), abs(samples[i] - samples[i - 1]), i)
        for i in range(max(at - radius, 1), min(at + radius + 1, len(samples)))
        if samples[i - 1] * samples[i] <= 0 and samples[i] != samples[i - 1]
    ]
    need(choices, "没有可用过零点")
    return min(choices)[2]


def crossfade(a, b, n):
    integer(n, 2, min(len(a), len(b)))
    mix = []
    for i in range(n):
        theta = pi / 2 * i / (n - 1)
        v = round(a[i - n] * cos(theta) + b[i] * sin(theta))
        need(-32768 <= v <= 32767, "叠化削顶")
        mix.append(v)
    return list(a[:-n]) + mix + list(b[n:])


def duck(samples, windows, attack, release, gain):
    integer(attack, 1)
    integer(release, 1)
    need(0 <= gain <= 1, "无效衰减")
    levels = [1.0] * len(samples)
    for a, b in windows:
        integer(b, integer(a) + 1, len(samples))
        for i in range(max(0, a - attack), min(len(samples), b + release)):
            distance = max(0, (a - i) / attack, (i - b + 1) / release)
            levels[i] = min(levels[i], gain + (1 - gain) * distance)
    return [round(v * k) for v, k in zip(samples, levels)]


def wrap(label, width=36):
    rows = []
    row = ""
    width = integer(width, 2, 200)
    used = 0
    for c in text(label, 1000):
        size = 0 if combining(c) else (2 if east_asian_width(c) in "FW" else 1)
        if used + size > width and c not in "，。！？、；：！？）】,.!?":
            rows.append(row.rstrip())
            row = ""
            used = 0
        if not row and c.isspace():
            continue
        row += c
        used += size
    return rows + [row.rstrip()]


def stamp(t, fps, vtt):
    ms = integer(t) * 1000 / rate(fps)
    s, rem = divmod((2 * ms.numerator + ms.denominator) // (2 * ms.denominator), 1000)
    return f"{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}{'.' if vtt else ','}{rem:03}"


def captions(p, track="T1", vtt=True):
    rows = ledger(p)[track]
    out = ["WEBVTT\n"] if vtt else []
    for i, c in enumerate(rows, 1):
        start = stamp(c["start"], p["fps"], vtt)
        stop = stamp(c["stop"], p["fps"], vtt)
        lines = "\n".join(html.escape(row, quote=False) for row in wrap(c["label"]))
        out.append(f"{i}\n{start} --> {stop}\n{lines}\n")
    return "\n".join(out)


def _views(p, row):
    """Piecewise source function, insensitive to renames and editorial splits."""
    for c in row:
        delta = step(p, c)
        intercept = position(p, c, 0)
        media = p["assets"][c["asset"]]
        label = c.get("label") if c["track"].startswith("T") else None
        yield (
            c["start"],
            c["stop"],
            (
                media["sha256"],
                media.get("silent_tail", 0),
                rate(p["fps"]),
                delta,
                intercept,
                label,
            ),
        )


def diff(before, after):
    a, b = ledger(before), ledger(after)
    result = defaultdict(list)
    for track in sorted(set(a) | set(b)):
        pairs = [
            list(_views(p, r.get(track, []))) for p, r in ((before, a), (after, b))
        ]
        edges = sorted(
            {edge for segments in pairs for lo, hi, _ in segments for edge in (lo, hi)}
        )
        i = [0, 0]
        for lo, hi in itertools.pairwise(edges):
            active = []
            for side, segments in enumerate(pairs):
                while i[side] < len(segments) and segments[i[side]][1] <= lo:
                    i[side] += 1
                k = i[side]
                active.append(
                    segments[k][2]
                    if k < len(segments) and segments[k][0] <= lo
                    else None
                )
            if active[0] != active[1]:
                spans = result[track]
                if spans and spans[-1][1] == lo:
                    spans[-1][1] = hi
                else:
                    spans.append([lo, hi])
    return dict(result)


def expand(spans, limit, transitions=()):
    """Half-open transitions. Propagate through any overlapping blend windows."""
    ranges = []
    for lo, hi in spans:
        integer(hi, integer(lo) + 1, limit)
        ranges.append((lo, hi, True))
    for a, b in transitions:
        integer(b, integer(a) + 1, limit)
        ranges.append((a, b, False))
    merged = []
    for a, b, changed in sorted(ranges):
        if merged and merged[-1][1] > a:
            merged[-1][1] = max(merged[-1][1], b)
            merged[-1][2] |= changed
        else:
            merged.append([a, b, changed])
    return [[a, b] for a, b, changed in merged if changed]


def visible(spans, opaque):
    """Subtract proven full-frame, unchanged overlays only."""
    blocks = expand(opaque, 10**12)
    out = []
    j = 0
    for lo, hi in expand(spans, 10**12):
        while j < len(blocks) and blocks[j][1] <= lo:
            j += 1
        i = j
        while i < len(blocks) and blocks[i][0] < hi:
            a, b = blocks[i]
            if a > lo:
                out.append([lo, a])
            lo = max(lo, b)
            i += 1
        if lo < hi:
            out.append([lo, hi])
    return out


def reanchor(before, after, clip_id, t):
    ledger(before)
    ledger(after)
    c = next((x for x in before["clips"] if x["id"] == clip_id), None)
    need(c and c["start"] <= t < c["stop"], "原审片点无效")
    key = before["assets"][c["asset"]]
    src = position(before, c, t)
    matches = []
    for x in after["clips"]:
        if key != after["assets"][x["asset"]] or x["track"] != c["track"]:
            continue
        d = step(after, x)
        if not d:
            if rational(x["src"]) == src:
                matches.append([x["start"], x["stop"]])
            continue
        frame = x["start"] + (src - rational(x["src"])) / d
        if frame.denominator == 1 and x["start"] <= frame < x["stop"]:
            matches.append([int(frame), int(frame) + 1])
    return sorted(matches)


def rebuild_order(inputs, changed):
    children = defaultdict(list)
    indegree = {}
    for node, deps in inputs.items():
        need(
            len(set(deps)) == len(deps) and all(d in inputs for d in deps),
            "未知或重复依赖",
        )
        indegree[node] = len(deps)
        for d in deps:
            children[d].append(node)
    dirty = set(changed)
    need(dirty <= inputs.keys(), "未知资产")
    queue = sorted(k for k, v in indegree.items() if not v)
    for node in queue:
        for child in sorted(children[node]):
            if node in dirty:
                dirty.add(child)
            indegree[child] -= 1
            if not indegree[child]:
                queue.append(child)
    need(len(queue) == len(inputs), "依赖成环")
    return [k for k in queue if k in dirty]


def chunks(spans, cuts, limit, length, pad=0):
    """Core ranges are distinct. Include source context without crossing cuts."""
    integer(length, 1)
    integer(pad)
    boundaries = [0] + [integer(c, 1, limit - 1) for c in cuts] + [limit]
    need(boundaries == sorted(set(boundaries)), "切点重复或错序")
    result = []
    for l, r in expand(spans, limit):
        while l < r:
            j = bisect_right(boundaries, l)
            end = min(r, boundaries[j], l + length)
            result.append(
                {
                    "core": [l, end],
                    "read": [
                        max(boundaries[j - 1], l - pad),
                        min(boundaries[j], end + pad),
                    ],
                }
            )
            l = end
    return result


def pending(plan, receipt, blobs, revision):
    """Do not accept a hash alone: bind the revision and both window edges."""
    missing = []
    for task in plan:
        key = signature([sha(revision), task])
        if not blobs.get(key) or receipt.get(key) != sha256(blobs[key]):
            missing.append(task)
    return missing


def seams(images, cuts, threshold):
    need(0 <= threshold <= 255 and images, "无效阈值或空帧组")
    alarms = []
    prev = None
    for i, frame in enumerate(images):
        need(frame.mode == "RGB" and frame.size == images[0].size, "帧格式变化")
        cur = frame.tobytes()
        if prev is not None and i not in cuts:
            mad = sum(abs(a - b) for a, b in zip(prev, cur)) / len(cur)
            if mad > threshold:
                alarms.append((i, mad))
        prev = cur
    return alarms


def protected(original, updated, windows):
    need(len(original) == len(updated) and len(original) % 2 == 0, "PCM16 长度不一致")
    windows = expand(windows, len(original) // 2)
    for a, b in visible([[0, len(original) // 2]], windows):
        need(
            updated[a * 2 : b * 2] == original[a * 2 : b * 2],
            f"授权范围外存在差异 {a}–{b}",
        )
    return True


def merge(base, a, b):
    """Merge independent clip edits, detect delete/edit and new overlaps."""
    docs = (base, a, b)
    for p in docs:
        ledger(p)
        need(
            all(p[k] == base[k] for k in ("locks", "fps", "assets")),
            "需先对齐资产或锁定状态",
        )
    sets = [{c["id"]: c for c in p["clips"]} for p in docs]
    out = []
    for k in sorted(set.union(*(set(s) for s in sets))):
        src, left, right = [rows.get(k) for rows in sets]
        need(left == right or left == src or right == src, f"{k} 并行编辑冲突")
        result = right if left == src else left
        if src != result:
            need(
                all(not c or c["track"] not in base["locks"] for c in (src, result)),
                "禁止合并锁定轨",
            )
        if result:
            out.append(result)
    merged = deepcopy(dict(base, clips=out))
    ledger(merged)
    return merged
