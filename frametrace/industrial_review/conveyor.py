"""Operation 24. Speed logger input and shot-aware camera/sound retiming."""

import math
import re
from bisect import bisect_right
from fractions import Fraction
from itertools import accumulate, pairwise

from .common import (
    digest,
    fields,
    ident,
    integer,
    items,
    need,
    number,
    outcome,
    ratio,
    vector,
)


def _fps(v):
    if type(v) is str:
        need(re.fullmatch(r"[1-9][0-9]{0,5}/[1-9][0-9]{0,5}", v), "请使用精确帧率分数")
        rate = Fraction(v)
        need(1 <= rate <= 240, "帧率超限")
        return rate
    return ratio(v, 1, 240)


def _profile(data, key):
    curve = []
    s = Fraction(0)
    for sample in items(data, 10000, 2):
        fields(sample, "ms m_s")
        t = Fraction(integer(sample["ms"], 0, 86400000), 1000)
        v = ratio(sample["m_s"], 0, 10000)
        if curve:
            t0, v0, _ = curve[-1]
            need(t > t0, f"{key} 时码倒序或重复")
            s += (t - t0) * (v + v0) / 2
        else:
            need(t == 0, f"{key} 缺起点")
        curve.append((t, v, s))
    need(s > 0, f"{key} 全部速度为零")
    need(curve[-1][2] > curve[-2][2], f"{key} 末端停车请单列为停留时间")
    return curve


def _distance(curve, elapsed):
    index = bisect_right(curve, elapsed, key=lambda r: r[0]) - 1
    t, v, s = curve[index]
    if index == len(curve) - 1:
        return s, v
    end, other, _ = curve[index + 1]
    speed = v + (other - v) * (elapsed - t) / (end - t)
    return s + (speed + v) * (elapsed - t) / 2, speed


def _xyz(path, breaks, s):
    if s >= breaks[-1]:
        return list(path[-1])
    i = bisect_right(breaks, s) - 1
    u = (s - breaks[i]) / (breaks[i + 1] - breaks[i])
    return [x + u * (y - x) for x, y in zip(path[i], path[i + 1])]


def _tangent(p, q, v):
    return [float(v) * (b - a) / math.dist(p, q) for a, b in zip(p, q)]


def measured_belt(d):
    fields(d, "origin destination start_frame fps audio_hz legs telemetry")
    settings = fields(
        d["telemetry"], "samples offset_m max_accel_m_s2 max_step_m_s max_gap_ms"
    )
    table = settings["samples"]
    offset = vector(settings["offset_m"])
    need(math.hypot(*offset) > 1e-7, "跟拍机位不能与目标重合")
    max_accel = ratio(settings["max_accel_m_s2"], 0, 10000)
    max_step = number(settings["max_step_m_s"], 0, 10000)
    max_gap = Fraction(integer(settings["max_gap_ms"], 1, 86400000), 1000)
    fps = _fps(d["fps"])
    hz = integer(d["audio_hz"], 8000, 192000)
    first = integer(d["start_frame"], 0, 24000000)
    t = Fraction(first) / fps
    node = ident(d["origin"])
    legs = items(d["legs"], 128)
    need(
        type(table) is dict
        and len(table) == len(legs)
        and set(table) == {ident(l["id"]) for l in legs},
        "测点和输送段不一一对应",
    )
    need(
        sum(len(items(v, 10000, 2)) for v in table.values()) <= 50000,
        "日志超过五万个测点，请按章节拆分",
    )
    rows = []
    edits = []
    blocked = []
    issues = []
    points = {}
    warnings = []
    prior = None
    for leg in legs:
        fields(
            leg,
            "id source target path_m start_m_s end_m_s dwell_s transition_s arrive_frame locked audio_sample",
        )
        key = leg["id"]
        need(
            node == ident(leg["source"]) and node != ident(leg["target"]),
            "输送路径断开",
        )
        path = [vector(p) for p in items(leg["path_m"], 128, 2)]
        lengths = [math.dist(a, b) for a, b in pairwise(path)]
        need(
            min(lengths) > 1e-7 and math.fsum(lengths) <= 1e6,
            "输送路径长度或重合点异常",
        )
        for name, p in ((node, path[0]), (leg["target"], path[-1])):
            need(name not in points or points[name] == p, "交接点世界坐标不一致")
            points[name] = p
        node = leg["target"]
        breaks = [0, *accumulate(lengths)]
        profile = _profile(table[key], key)
        need(
            profile[0][1] == ratio(leg["start_m_s"], 0, 10000)
            and profile[-1][1] == ratio(leg["end_m_s"], 0, 10000),
            f"{key} 首尾速度与记录不符",
        )
        duration, exit_speed, travel = profile[-1]
        error = float(travel) - math.fsum(lengths)
        need(
            abs(error) <= min(0.001, math.fsum(lengths) * 0.001),
            f"{key} 速度积分与路径长度不符",
        )
        for (a, v, _), (b, w, _) in pairwise(profile):
            if b - a > max_gap:
                warnings.append(
                    {"id": key, "code": "telemetry_gap", "ms": int(a * 1000)}
                )
            if abs(w - v) > max_accel * (b - a):
                warnings.append(
                    {"id": key, "code": "acceleration", "ms": int(a * 1000)}
                )
        incoming = _tangent(path[0], path[1], profile[0][1])
        if prior is not None:
            jump = math.dist(prior, incoming)
            if jump > max_step:
                warnings.append({"id": key, "code": "handoff", "delta_m_s": jump})
        # Check tangent discontinuities at interior path vertices too.
        for i, s in enumerate(breaks[1:-1], 1):
            right = bisect_right(profile, s, key=lambda v: v[2])
            if not 0 < right < len(profile):
                continue
            _, v, origin = profile[right - 1]
            _, w, end = profile[right]
            speed = math.sqrt(
                max(
                    0,
                    float(v * v)
                    + (float(s) - float(origin))
                    * float((w * w - v * v) / (end - origin)),
                )
            )
            jump = math.dist(
                _tangent(path[i - 1], path[i], speed),
                _tangent(path[i], path[i + 1], speed),
            )
            if jump > max_step:
                warnings.append(
                    {"id": key, "code": "bend", "point": i, "delta_m_s": jump}
                )
        dwell = ratio(leg["dwell_s"], 0, 86400)
        transition = ratio(leg["transition_s"], 0, 86400)
        prior = (
            None if dwell or transition else _tangent(path[-2], path[-1], exit_speed)
        )
        arrival = t + duration
        release = arrival + dwell + transition
        need(
            release <= 86400 and math.ceil(release * fps) - first <= 60000,
            "单次预览最多六万帧，绝对时码不超过一天",
        )
        arrive = math.ceil(arrival * fps)
        audio = math.ceil(arrival * hz)
        frame_delta = arrive - integer(leg["arrive_frame"], 0, 24000000)
        sample_delta = audio - integer(leg["audio_sample"], 0, 86400 * hz)
        need(type(leg["locked"]) is bool, "锁定须为布尔值")
        if leg["locked"] and (frame_delta or sample_delta):
            blocked.append(key)
        if frame_delta or sample_delta:
            edits.append({"id": key, "camera_frame": arrive, "audio_sample": audio})
        start = math.ceil(t * fps)
        finish = math.ceil(release * fps)
        follow = []
        for frame in range(start, finish):
            elapsed = min(Fraction(frame) / fps - t, duration)
            s, v = _distance(profile, elapsed)
            point = (
                list(path[-1]) if elapsed == duration else _xyz(path, breaks, float(s))
            )
            follow.append(
                {
                    "frame": frame,
                    "target_m": point,
                    "camera_m": [x + y for x, y in zip(point, offset)],
                    "m_s": 0 if elapsed == duration else float(v),
                }
            )
        rows.append(
            {
                "id": key,
                "start_frame": start,
                "arrive_frame": arrive,
                "release_frame": finish,
                "hold_until_frame": math.ceil((arrival + dwell) * fps),
                "audio_sample": audio,
                "exact_seconds": str(arrival),
                "locked": leg["locked"],
                "delta_frames": frame_delta,
                "delta_samples": sample_delta,
                "within_one_frame": abs(frame_delta) <= 1
                and abs(sample_delta) * fps <= hz,
                "distance_error_m": error,
                "integrated_m": float(travel),
                "tracking": follow,
                "endpoint_m": path[-1],
            }
        )
        t = release
    need(
        node == ident(d["destination"]) and node != d["origin"], "没有接到指定的终点仓"
    )
    if blocked:
        issues.append("锁定机位或声轨会移动，整批禁止应用")
    if warnings:
        issues.append("采样缺口、速度突变或交接方向变化需复核")
    if edits:
        issues.append("原声画时窗有变化，请先确认联动")
    return outcome(
        issues,
        segments=rows,
        blocked=blocked,
        affected=[v["id"] for v in edits],
        proposed_cues=[] if blocked or warnings else edits,
        alerts=warnings,
        last_frame=math.ceil(t * fps),
        fps=d["fps"],
        sample_rate=hz,
        telemetry_sha256=digest(table),
        scope="按相对毫秒对速度线性插值、沿折线积分。停留与过渡保持交接点。未认证测速设备、实际料流或人工验收。",
    )
