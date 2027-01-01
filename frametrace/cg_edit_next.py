"""Frame based non-destructive edit decisions. Intervals are [start,stop)."""

import itertools
import json
import re
from bisect import bisect_right
from collections import defaultdict
from copy import deepcopy
from fractions import Fraction
from math import ceil, floor
from threading import RLock
from types import MappingProxyType

from .advisor.cases_core import integer, items, need, sha, text, token
from .power_review.common import fields, sha256


def signature(data):
    return sha256(
        json.dumps(
            data,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    )


def rational(value):
    need(
        type(value) in (str, int)
        and re.fullmatch(r"-?\d{1,25}(/[1-9]\d{0,19})?", str(value)),
        "需要整数或有理数",
    )
    return Fraction(value)


def rate(fps):
    x = rational(fps)
    need(1 <= x <= 240, "帧率超限")
    return x


def step(p, c):
    return rational(c["speed"]) * rate(p["assets"][c["asset"]]["fps"]) / rate(p["fps"])


def position(p, c, t):
    return rational(c["src"]) + (t - c["start"]) * step(p, c)


def ledger(p):
    fields(p, "assets fps locks clips")
    rate(p["fps"])
    need(type(p["assets"]) is dict and 0 < len(p["assets"]) <= 50000, "缺少源")
    for k, m in p["assets"].items():
        token(k)
        fields(m, "frames fps sha256", "silent_tail views")
        integer(m.get("silent_tail", 0), 0, 48000)
        integer(m["frames"], 1)
        if "views" in m:
            last = 0
            for stop, name in items(m["views"], 100000):
                last = integer(stop, last + 1, m["frames"])
                token(name)
            need(last == m["frames"], "源机位覆盖不完整")
        rate(m["fps"])
        sha(m["sha256"])
    locks = [token(l) for l in items(p["locks"], 256, True)]
    need(len(set(locks)) == len(locks), "锁重复")
    tracks = defaultdict(list)
    seen = set()
    for c in items(p["clips"], 100000, True):
        fields(c, "id track start stop asset src speed", "group label")
        need(
            token(c["id"]) not in seen and token(c["asset"]) in p["assets"],
            "重复实例或丢失源",
        )
        seen.add(c["id"])
        if "group" in c:
            token(c["group"])
        if "label" in c:
            text(c["label"], 1000)
        integer(c["stop"], integer(c["start"]) + 1)
        s = rational(c["src"])
        e = s + (c["stop"] - 1 - c["start"]) * step(p, c)
        need(
            0 <= min(s, e) and max(s, e) < p["assets"][c["asset"]]["frames"],
            "采样越过素材",
        )
        tracks[token(c["track"])].append(c)
    for row in tracks.values():
        row.sort(key=lambda c: c["start"])
        need(
            all(x["stop"] <= y["start"] for x, y in itertools.pairwise(row)), "同轨冲突"
        )
    return dict(tracks)


def board(total, weights, minimum=1):
    weights = [integer(w, 1) for w in items(weights, 50000)]
    extra = integer(total, integer(minimum, 1) * len(weights)) - minimum * len(weights)
    weight = sum(weights)
    parts = [divmod(extra * w, weight) for w in weights]
    lengths = [a + minimum for a, _ in parts]
    for i in sorted(range(len(weights)), key=lambda i: -parts[i][1])[
        : total - sum(lengths)
    ]:
        lengths[i] += 1
    return lengths


class Index:
    """Immutable clip views; only the lifetime of the bound revision is mutable."""

    __slots__ = ("_constraints", "_gate", "_revision", "_starts", "_tracks", "_valid")

    def __init__(self, p):
        snapshot = deepcopy(p)
        tracks = ledger(snapshot)
        self._revision = signature(snapshot)
        self._gate = RLock()
        self._valid = True
        self._tracks = MappingProxyType(
            {k: tuple(MappingProxyType(c) for c in row) for k, row in tracks.items()}
        )
        self._starts = MappingProxyType(
            {k: tuple(c["start"] for c in row) for k, row in tracks.items()}
        )
        constraints = {}
        locks = frozenset(snapshot["locks"])
        for k, row in self._tracks.items():
            for c in row:
                origin = rational(c["src"])
                delta = step(snapshot, c)
                distance = (c["stop"] - c["start"] - 1) * delta
                limit = snapshot["assets"][c["asset"]]["frames"]
                # An affine time map is bounded by the two endpoint samples.
                constraints[c["id"]] = (
                    c,
                    origin,
                    delta,
                    max(0, -distance),
                    min(limit, limit - distance),
                    k in locks,
                )
        self._constraints = MappingProxyType(constraints)

    @property
    def tracks(self):
        return self._tracks

    @property
    def starts(self):
        return self._starts

    @property
    def revision(self):
        return self._revision

    def invalidate(self):
        """Retire a superseded preview index. Historical read queries remain safe."""
        with self._gate:
            self._valid = False

    def preview_slips(self, operations, base):
        """Touch only addressed clips; base must come from the active document."""
        with self._gate:
            need(self._valid and base == self._revision, "预览版本已失效")
            ops = []
            candidates = {}
            for raw in items(operations, 128):
                op = fields(raw, "op id delta").copy()
                need(op["op"] == "slip", "预览只支持移源")
                key = token(op["id"])
                cst = self._constraints.get(key)
                need(cst, "片段不存在")
                _, origin, delta, lo, hi, locked = cst
                need(not locked, "轨道锁定")
                x = (
                    candidates.get(key, origin)
                    + integer(op["delta"], -(10**9), 10**9) * delta
                )
                need(lo <= x < hi, "采样越过素材")
                rational(str(x))
                candidates[key] = x
                ops.append(op)
            changes = defaultdict(list)
            sources = {}
            for key, x in candidates.items():
                c, origin, *_ = self._constraints[key]
                sources[key] = str(x)
                if x != origin:
                    changes[c["track"]].append([c["start"], c["stop"]])
            dirty = {}
            for k, ranges in changes.items():
                compact = []
                for a, b in sorted(ranges):
                    if compact and compact[-1][1] == a:
                        compact[-1][1] = b
                    else:
                        compact.append([a, b])
                dirty[k] = compact
            return {
                "base": base,
                "operations": ops,
                "sources": sources,
                "changed": dirty,
            }

    def commit_slips(self, project, preview):
        """Recheck live document and all invariants; never trust a preview patch."""
        with self._gate:
            fields(preview, "base operations sources changed")
            bound = self.preview_slips(preview["operations"], preview["base"])
            need(signature(bound) == signature(preview), "预览结果已变化")
            # The editor owns the mutable input. Freeze before revision comparison.
            current = deepcopy(project)
            result = edit(current, bound["operations"], bound["base"])
            need(signature(project) == self.revision, "提交期间版本已变化")
            self._valid = False
            return result

    def span(self, track, a, b):
        integer(b, integer(a) + 1)
        row = self.tracks[track]
        i = max(0, bisect_right(self.starts[track], a) - 1)
        while i < len(row) and row[i]["start"] < b:
            if row[i]["stop"] > a:
                yield dict(row[i])
            i += 1

    def gaps(self, track, a, b):
        out = []
        for c in self.span(track, a, b):
            if a < c["start"]:
                out.append([a, c["start"]])
            a = c["stop"]
        if a < b:
            out.append([a, b])
        return out


def conform(p, c):
    x = rational(c["src"])
    d = step(p, c)
    for _ in range(c["start"], c["stop"]):
        yield floor(x)
        x += d


def vfr(edges, clock, fps):
    """Last timestamp marks the exclusive end. Input timebase in seconds per tick."""
    edges = [integer(x) for x in items(edges, 1000000)]
    need(
        len(edges) >= 2 and all(a < b for a, b in itertools.pairwise(edges)),
        "VFR 时间戳不递增",
    )
    scale = rational(clock) * rate(fps)
    n = ceil((edges[-1] - edges[0]) * scale)
    need(scale > 0 and n <= 2000000, "VFR 时长异常")
    return [
        bisect_right(edges, edges[0] + Fraction(i, 1) / scale) - 1 for i in range(n)
    ]


def tc(t, fps):
    r = rate(fps)
    nominal = round(r)
    drop = nominal // 15 if r in (Fraction(30000, 1001), Fraction(60000, 1001)) else 0
    need(drop or r.denominator == 1 and nominal < 100, "不支持该 EDL 帧率")
    integer(t)
    if drop:
        ten, tick = divmod(t, nominal * 600 - drop * 9)
        t += drop * (ten * 9 + max(0, (tick - drop) // (60 * nominal - drop)))
    seconds, f = divmod(t, nominal)
    need(seconds < 86400, "不允许跨日回卷")
    return f"{seconds // 3600:02}:{seconds // 60 % 60:02}:{seconds % 60:02}{';' if drop else ':'}{f:02}"


def handles(p, c):
    d = step(p, c)
    if not d:
        return None, None
    n = p["assets"][c["asset"]]["frames"]
    x = rational(c["src"])
    y = position(p, c, c["stop"] - 1)
    if d > 0:
        return floor(x / d), ceil((n - y) / d) - 1
    return ceil((n - x) / -d) - 1, floor(y / -d)


def snap(t, limit, markers):
    a = integer(t)
    limit = integer(limit)
    return min(
        (
            (abs(x - a), priority, x)
            for priority, row in enumerate(markers)
            for x in row
            if abs(integer(x) - a) <= limit
        ),
        default=(0, 0, a),
    )[2]


def multicam(cuts, angles, event):
    out = []
    for angle, start, stop in cuts:
        src = angles[angle]
        need(
            src["event"] == event and (not out or out[-1]["stop"] == start),
            "异事件或漏帧",
        )
        offset = integer(src["offset"], -(10**9))
        need(
            0
            <= integer(start) + offset
            < integer(stop) + offset
            <= integer(src["frames"]),
            "机位缺帧",
        )
        out.append(
            {"angle": angle, "start": start, "stop": stop, "src": start + offset}
        )
    need(out, "缺少切点")
    return out


def overlay(w, h, size, margin, occupied):
    """Try bottom then top title safe areas. Obstacles use x,y,width,height."""
    width, height = [integer(x, 1) for x in size]
    m = integer(margin)
    x = (integer(w, 1) - width) // 2
    for y in (integer(h, 1) - height - m, m):
        if (
            x >= m
            and m <= y <= h - height - m
            and all(
                a + c <= x or a >= x + width or b + d <= y or b >= y + height
                for a, b, c, d in occupied
            )
        ):
            return [x, y, width, height]
    raise ValueError("安全区被标注占用")


def _shift(c, n):
    c["start"] += n
    c["stop"] += n


def _head(p, c, t):
    c["src"] = str(position(p, c, t))
    c["start"] = t


def _cut(p, c, t, name):
    need(c["start"] < t < c["stop"], "剪切点须在片段内")
    right = dict(c, id=token(name))
    _head(p, right, t)
    c["stop"] = t
    p["clips"].append(right)
    return right


def edit(p, operations, base):
    need(signature(p) == base, "版本已变更")
    q = deepcopy(p)
    tracks = ledger(q)
    for op in items(operations, 128):
        need(type(op) is dict, "无效指令")
        kind = op.get("op")
        old = {k: deepcopy(tracks.get(k, [])) for k in q["locks"]}
        if kind in ("split", "roll", "slip", "slide", "ripple"):
            fields(op, "op id at right" if kind == "split" else "op id delta")
            c = next((c for c in q["clips"] if c["id"] == op["id"]), None)
            need(c, "片段不存在")
            row = tracks[c["track"]]
            i = row.index(c)
            if kind == "split":
                _cut(q, c, integer(op["at"]), op["right"])
            else:
                d = integer(op["delta"], -(10**9), 10**9)
                if kind == "slip":
                    c["src"] = str(position(q, c, c["start"] + d))
                elif kind == "ripple":
                    cut = c["stop"]
                    linked = {
                        x["track"]
                        for x in q["clips"]
                        if x == c or ("group" in c and c["group"] == x.get("group"))
                    }
                    for k in linked:
                        for x in tracks[k]:
                            if x["start"] >= cut:
                                _shift(x, d)
                            elif x["stop"] == cut:
                                x["stop"] += d
                            else:
                                need(x["stop"] < cut, "联动轨跨越切点，请先切开")
                else:
                    need(
                        i + 1 < len(row) and row[i + 1]["start"] == c["stop"],
                        "缺右邻片",
                    )
                    right = row[i + 1]
                    _head(q, right, right["start"] + d)
                    if kind == "slide":
                        need(i and row[i - 1]["stop"] == c["start"], "缺左邻片")
                        row[i - 1]["stop"] += d
                        _shift(c, d)
                    else:
                        c["stop"] += d
        elif kind in ("lift", "close"):
            fields(op, "op track start stop")
            row = tracks.get(op["track"], [])
            a = integer(op["start"])
            b = integer(op["stop"], a + 1)
            if kind == "lift":
                for x in row:
                    l, r = x["start"], x["stop"]
                    if l >= b or r <= a:
                        continue
                    if l < a and b < r:
                        _cut(q, x, b, x["id"] + ".tail")
                        x["stop"] = a
                    elif l < a:
                        x["stop"] = a
                    elif b < r:
                        _head(q, x, b)
                    else:
                        q["clips"].remove(x)
            else:
                need(
                    row
                    and row[-1]["stop"] > b
                    and all(x["stop"] <= a or x["start"] >= b for x in row),
                    "不是空隙",
                )
                for x in row:
                    if x["start"] >= b:
                        _shift(x, a - b)
        elif kind in ("insert", "overwrite"):
            fields(op, "op clip")
            clip = deepcopy(
                fields(op["clip"], "track start stop id speed src asset", "group label")
            )
            a = integer(clip["start"])
            b = integer(clip["stop"], a + 1)
            k = token(clip["track"])
            if kind == "overwrite":
                q = edit(
                    q, [{"op": "lift", "track": k, "start": a, "stop": b}], signature(q)
                )
            else:
                for x in tracks.get(k, []):
                    if x["start"] < a < x["stop"]:
                        x = _cut(q, x, a, x["id"] + ".tail")
                    if x["start"] >= a:
                        _shift(x, b - a)
            q["clips"].append(clip)
        else:
            raise ValueError("未知编辑操作")
        tracks = ledger(q)
        need(all(tracks.get(k, []) == v for k, v in old.items()), "轨道锁定")
    return q


def undo(current, previous, ops):
    need(edit(previous, ops, signature(previous)) == current, "撤销会覆盖后续更改")
    return deepcopy(previous)
