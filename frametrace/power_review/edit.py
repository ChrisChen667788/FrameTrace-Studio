"""Bounded transaction editor for independent nested tracks. No timeline writes."""

from bisect import bisect_right
from copy import deepcopy
from fractions import Fraction

from ..advisor import cases_power as legacy
from ..advisor.cases_core import (
    boolean,
    digest,
    enum,
    integer,
    items,
    need,
    ratio,
    rows,
    sha,
    token,
)
from .common import fields


def _end(c):
    return c["at"] + c["duration"]


def _keyframes(c):
    last = -1
    for key in items(c["keys"], 256, True):
        fields(key, "frame value curve")
        n = integer(key["frame"], 0, c["duration"] - 1)
        integer(key["value"], -100000, 100000)
        enum(key["curve"], ("linear", "ease", "hold"))
        need(n > last, "关键帧时间须唯一且升序")
        last = n


def _value(c, frame):
    keys = c["keys"]
    if not keys:
        return None
    i = bisect_right([k["frame"] for k in keys], frame) - 1
    before = keys[max(i, 0)]
    if i < 0 or i == len(keys) - 1 or before["curve"] == "hold":
        return before["value"]
    after = keys[i + 1]
    t = Fraction(frame - before["frame"], after["frame"] - before["frame"])
    if before["curve"] == "ease":
        t = t * t * (3 - 2 * t)
    return round(float(before["value"] + (after["value"] - before["value"]) * t), 6)


def _validate(track, limit):
    last = 0
    for i, c in enumerate(track["clips"]):
        n = integer(c["duration"], 1, limit)
        at = integer(c["at"], 0, limit)
        need(at >= last and at + n <= limit, "镜头重叠或超过序列末端")
        speed = ratio(c["speed"])
        src = integer(c["in"], 0)
        end = src + n * speed
        need(end <= integer(c["source_frames"], 1), "素材尾部余量不足")
        fade = integer(c["dissolve"], 0, limit)
        _keyframes(c)
        if fade:
            prev = track["clips"][i - 1]
            need(i > 0 and at == last, "叠化要求两个相邻镜头")
            left, right = fade // 2, fade - fade // 2
            need(fade >= 2 and fade <= min(n, prev["duration"]), "短素材不足以叠化")
            need(
                (prev["dissolve"] + 1) // 2 + left <= prev["duration"],
                "叠化覆盖范围相撞",
            )
            need(
                src >= left * speed
                and prev["in"] + (prev["duration"] + right) * ratio(prev["speed"])
                <= prev["source_frames"],
                "叠化手柄余量不足",
            )
        last = at + n


def _state(doc):
    fields(doc, "frames fps rate tracks")
    limit = integer(doc["frames"], 1, 10**8)
    need(1 <= ratio(doc["fps"]) <= 240, "不支持的帧率")
    integer(doc["rate"], 8000, 192000)
    tracks = rows(items(doc["tracks"], 64))
    protected = set()
    allkeys = set()
    for k, t in tracks.items():
        fields(t, "id parent locked clips locks")
        boolean(t["locked"])
        need(t["parent"] is None or token(t["parent"]) in tracks, "父序列缺失")
        unique = rows(t["clips"])
        need(not allkeys.intersection(unique), "镜头标识必须全局唯一")
        allkeys.update(unique)
        for c in t["clips"]:
            fields(c, "id at duration source_frames in speed dissolve keys")
        _validate(t, limit)
        legacy._ranges(t["locks"], limit, empty=True)
    for k, t in tracks.items():
        visited = set()
        while t is not None:
            need(t["id"] not in visited, "嵌套轨道循环")
            visited.add(t["id"])
            if t["locked"]:
                protected.add(k)
            t = tracks.get(t["parent"])
    return tracks, protected


def _window(clip):
    return [clip["at"] - clip["dissolve"] // 2, _end(clip)]


def _apply(op, t):
    kind = enum(op["kind"], ("trim", "shift", "key", "dissolve", "speed"))
    fields(
        op,
        "kind track clip "
        + {
            "key": "frame value curve",
            "shift": "delta",
            "trim": "delta ripple",
            "speed": "speed",
            "dissolve": "frames",
        }[kind],
    )
    i = next(i for i, c in enumerate(t["clips"]) if c["id"] == token(op["clip"]))
    c = t["clips"][i]
    before = deepcopy(c)
    changed = [_window(c)]
    if kind == "shift":
        c["at"] += integer(op["delta"], -(10**8), 10**8)
    elif kind == "speed":
        c["speed"] = str(ratio(op["speed"]))
    elif kind == "trim":
        delta = integer(op["delta"], -(10**8), 10**8)
        c["duration"] += delta
        if boolean(op["ripple"]):
            for later in t["clips"][i + 1 :]:
                changed.append(_window(later))
                later["at"] += delta
                changed.append(_window(later))
    elif kind == "dissolve":
        c["dissolve"] = integer(op["frames"])
    else:
        key = {k: op[k] for k in ("frame", "value", "curve")}
        frame = integer(key["frame"])
        c["keys"] = [v for v in c["keys"] if v["frame"] != frame] + [key]
        c["keys"].sort(key=lambda v: v["frame"])
    need(before != c, "事务包含无变化操作")
    changed.append(_window(c))
    # A clip also owns the outgoing transition into its right neighbour.
    if i + 1 < len(t["clips"]) and (dissolve := t["clips"][i + 1]["dissolve"]):
        for v in (before, c):
            changed.append([_end(v) - dissolve // 2, _end(v) + (dissolve + 1) // 2])
    return changed


def _linked(operations):
    total = 0
    for item in items(operations, 300):
        if item.get("kind") != "linked":
            group = [item]
        else:
            fields(item, "kind members change")
            change = item["change"]
            need(
                type(change) is dict
                and change.get("kind") in {"trim", "shift", "dissolve", "key", "speed"}
                and not set(change) & {"clip", "track"},
                "联动须用共同编辑参数",
            )
            group = []
            seen = set()
            for pair in items(item["members"], 64):
                fields(pair, "track clip")
                track = token(pair["track"])
                need(track not in seen, "联动轨道不能重复")
                seen.add(track)
                group.append({**pair, **change})
            need(len(group) >= 2, "联动须选择两条以上轨道")
        total += len(group)
        need(total <= 300, "联动展开后超过操作上限")
        yield from group


def frame_sources(doc, start, stop):
    """Return active handles and rational weights at each frame centre. Zero-based."""
    tracks, _ = _state(doc)
    integer(start, 0, doc["frames"] - 1)
    integer(stop, start + 1, min(doc["frames"], start + 240))
    rate = ratio(doc["fps"])
    samples = doc["rate"] / rate
    need(
        (stop - start) * sum(len(t["clips"]) for t in tracks.values()) <= 300000,
        "请缩小逐帧回读窗口",
    )
    result = []

    def layer(c, frame, weight):
        local = frame - c["at"]
        value = _value(c, min(max(local, 0), c["duration"] - 1))
        return {
            "clip": c["id"],
            "source": str(c["in"] + local * ratio(c["speed"])),
            "weight": str(weight),
            "key_value": value,
        }

    for f in range(start, stop):
        output = {}
        for k, t in tracks.items():
            current = []
            for i, c in enumerate(t["clips"]):
                fade = c["dissolve"]
                a = c["at"] - fade // 2
                if fade and a <= f < a + fade:
                    alpha = Fraction(2 * (f - a) + 1, 2 * fade)
                    current = [
                        layer(t["clips"][i - 1], f, 1 - alpha),
                        layer(c, f, alpha),
                    ]
                    break
                if c["at"] <= f < _end(c):
                    current = [layer(c, f, 1)]
            if current:
                output[k] = current
        result.append(
            {
                "frame": f,
                "samples": [round(f * samples), round((f + 1) * samples)],
                "tracks": output,
            }
        )
    return result


def edit(d):
    fields(d, "document operations", "probe readback")
    before = d["document"]
    document = deepcopy(before)
    tracks, locked = _state(document)
    patches = {}
    for op in _linked(d["operations"]):
        track = token(op["track"])
        need(track not in locked, "当前轨道或上层序列已锁定")
        t = tracks[track]
        changed = _apply(op, t)
        _validate(t, document["frames"])
        patches.setdefault(track, []).extend(changed)
        need(len(patches[track]) <= 5000, "影响范围过多，请拆分事务")
    previews = {}
    for k, changes in patches.items():
        t = tracks[k]
        locks = []
        while t is not None:
            locks.extend(t["locks"])
            t = tracks.get(t["parent"])
        merged = []
        for a, b in sorted(changes):
            if merged and merged[-1][1] >= a:
                merged[-1][1] = max(b, merged[-1][1])
            else:
                merged.append([a, b])
        previews[k] = legacy.patch(
            {
                "frames": document["frames"],
                "fps": document["fps"],
                "rate": document["rate"],
                "edits": merged,
                "locks": locks,
            }
        )
    probe = integer(d.get("probe", 0), 0, document["frames"] - 1)
    cursor = []
    for k, t in tracks.items():
        for c in t["clips"]:
            if c["at"] <= probe < _end(c):
                n = probe - c["at"]
                cursor.append(
                    {
                        "track": k,
                        "clip": c["id"],
                        "local": n,
                        "source": str(c["in"] + n * ratio(c["speed"])),
                        "key_value": _value(c, n),
                    }
                )
    extra = {}
    if "readback" in d:
        span = items(d["readback"], 2)
        need(len(span) == 2, "需要起止帧")
        extra["frames"] = frame_sources(document, *span)
    return {
        **extra,
        "document": document,
        "preview": cursor,
        "patches": previews,
        "protected_tracks": sorted(locked),
        "undo": {
            "operations": deepcopy(d["operations"]),
            "before": deepcopy(before),
            "before_digest": digest(before),
            "after_digest": digest(document),
        },
    }


def undo(d):
    fields(d, "document undo")
    patch = fields(d["undo"], "operations before before_digest after_digest")
    need(digest(d["document"]) == sha(patch["after_digest"]), "时间线已变化，拒绝覆盖")
    need(digest(patch["before"]) == sha(patch["before_digest"]), "原时间线摘要不一致")
    current, _ = _state(d["document"])
    restored, locked = _state(patch["before"])
    need(
        current.keys() == restored.keys()
        and all(current[k] == restored[k] for k in locked),
        "撤销范围与锁定状态冲突",
    )
    for k, t in current.items():
        need(
            all(t[x] == restored[k][x] for x in ("locked", "parent", "locks")),
            "撤销不能更改保护状态",
        )
    replay = edit({"document": patch["before"], "operations": patch["operations"]})
    need(replay["document"] == d["document"], "撤销重放与当前时间线不符")
    return {"document": deepcopy(patch["before"]), "digest": patch["before_digest"]}
