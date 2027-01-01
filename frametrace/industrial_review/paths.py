"""Local-space kinematics for particles and linked conveyors. No plate replacement."""

import itertools
import math
from fractions import Fraction

from ..advisor.plant import plant_trace
from .common import (
    fields,
    ident,
    integer,
    items,
    need,
    number,
    outcome,
    ratio,
    unit,
    vector,
)


def _rotate(v, axis, angle):
    cosine, sine = math.cos(angle), math.sin(angle)
    dot = sum(x * y for x, y in zip(v, axis))
    return [
        cosine * v[i]
        + (1 - cosine) * dot * axis[i]
        + sine * (axis[i - 2] * v[i - 1] - axis[i - 1] * v[i - 2])
        for i in range(3)
    ]


def trace(d):
    fields(d, "trace mount pause_frames camera_offset_mm fps")
    t, mount = d["trace"], d["mount"]
    fields(mount, "part pivot_mm axis start_deg turn_deg start_mm end_mm")
    ident(mount["part"])
    axis = unit(vector(mount["axis"]))
    pivot = vector(mount["pivot_mm"])
    start, end = vector(mount["start_mm"]), vector(mount["end_mm"])
    offset = vector(d["camera_offset_mm"])
    need(math.hypot(*offset) >= 1, "相机不能与粒子重合")
    theta = number(mount["start_deg"], -36000, 36000)
    turn = number(mount["turn_deg"], -36000, 36000)
    fps = integer(d["fps"], 1, 240)
    # Original evaluator checks continuity, port ownership and duplicate points.
    fields(t, "particle ports path first last")
    source = plant_trace(t)
    f0, f1 = t["first"], t["last"]
    pause = d["pause_frames"]
    need(
        type(pause) is dict and set(pause) <= set(source["port_frames"]),
        "停留点不在原路径上",
    )
    held = sum(integer(n, 0, 3000) for n in pause.values())
    travel = f1 - f0 - held
    need(travel >= len(t["path"]) - 1, "运动帧不足以逐点还原弯折与停留")
    distance = 0
    nodes = []
    prior = None
    for x in t["path"]:
        fields(x, "id p")
        if prior is not None:
            distance += math.dist(prior, x["p"])
        nodes.append((x["id"], x["p"], distance))
        prior = x["p"]
    # Nearest integral arrival keeps each bend exact, preserves the total
    # number of movement frames, and never jumps over an unsampled short leg.
    schedule = []
    total_pause = 0
    for name, p, s in nodes:
        ideal = f0 + travel * s / distance + total_pause
        at = math.floor(ideal + 0.5)
        need(not schedule or at > schedule[-1]["leave"], "弯折落在同一帧，请增加帧数")
        hold = pause.get(name, 0)
        schedule.append(
            {
                "port": name,
                "point_mm": p,
                "arrival": at,
                "leave": at + hold,
                "error_frames": at - ideal,
            }
        )
        total_pause += hold
    frames = []
    i = 0
    for frame in range(f0, f1 + 1):
        while i + 1 < len(nodes) and schedule[i + 1]["arrival"] <= frame:
            i += 1
        row = schedule[i]
        local = row["point_mm"]
        if frame > row["leave"]:
            nxt = schedule[i + 1]
            q = (frame - row["leave"]) / (nxt["arrival"] - row["leave"])
            local = [a + q * (b - a) for a, b in zip(local, nxt["point_mm"])]
        t0 = (frame - f0) / (f1 - f0)
        angle = math.radians(theta + turn * t0)
        pos = _rotate([x - y for x, y in zip(local, pivot)], axis, angle)
        world = [v + o + a + t0 * (b - a) for v, o, a, b in zip(pos, pivot, start, end)]
        cam = [x + y for x, y in zip(world, _rotate(offset, axis, angle))]
        need(max(map(abs, [*world, *cam])) <= 1_000_000, "相机坐标超出本地导出范围")
        frames.append(
            {
                "frame": frame,
                "segment": row["port"],
                "local_mm": local,
                "world_mm": world,
                "camera_mm": cam,
            }
        )
    return outcome(
        [],
        particle=source["particle"],
        part=mount["part"],
        fps=fps,
        events=schedule,
        path_length_mm=distance,
        frames=frames,
        plate_locked=True,
        replace_subject=False,
        blender={
            "schema": "frametrace.trace/1",
            "position_unit": "mm",
            "target": source["particle"],
            "axis": "-Z",
        },
        scope="部件局部折线与刚体轴转。匀速按弧长分配整帧，停留相对部件。底片保持锁定。",
    )


def belt(d):
    if "telemetry" in d:
        from .conveyor import measured_belt

        return measured_belt(d)
    fields(d, "origin destination start_frame fps audio_hz legs")
    fps = ratio(d["fps"], 1, 240)
    hz = integer(d["audio_hz"], 8000, 192000)
    first = integer(d["start_frame"])
    origin = ident(d["origin"])
    node = origin
    instant = Fraction(first) / fps
    rows = []
    points = {}
    ids = set()
    misaligned = []
    blocked = []
    for leg in items(d["legs"], 128):
        fields(
            leg,
            "id source target path_m start_m_s end_m_s dwell_s transition_s arrive_frame locked",
        )
        key = ident(leg["id"])
        need(key not in ids, "重复输送段")
        ids.add(key)
        need(
            node == ident(leg["source"]) and node != ident(leg["target"]),
            "输送路径断开",
        )
        polyline = [vector(p) for p in items(leg["path_m"], 64, 2)]
        lengths = [math.dist(a, b) for a, b in itertools.pairwise(polyline)]
        need(
            min(lengths) > 1e-7 and sum(lengths) <= 1e6, "请检查输送长度、单位和重复点"
        )
        for name, p in [(node, polyline[0]), (leg["target"], polyline[-1])]:
            need(name not in points or points[name] == p, "交接点世界坐标不一致")
            points[name] = p
        node = leg["target"]
        length = Fraction(str(math.fsum(lengths)))
        v0, v1 = ratio(leg["start_m_s"], 0, 10000), ratio(leg["end_m_s"], 0, 10000)
        need(v0 + v1 >= Fraction(1, 1000), "输送速度为零或过低")
        travel = 2 * length / (v0 + v1)
        dwell, transition = (
            ratio(leg["dwell_s"], 0, 86400),
            ratio(leg["transition_s"], 0, 86400),
        )
        arrival = instant + travel
        leave = arrival + dwell + transition
        need(leave <= 86400, "单片最长 24 小时")
        actual = math.ceil(arrival * fps)
        expected = integer(leg["arrive_frame"], 0, 24000000)
        need(type(leg["locked"]) is bool, "锁定项须为布尔值")
        if actual != expected:
            misaligned.append(key)
        if leg["locked"] and actual != expected:
            blocked.append(key)
        # Motion keys contain exact endpoint times and speed changes. Interpolate
        # arc distance quadratically under constant tangential acceleration.
        breaks = [0, *itertools.accumulate(lengths)]
        knots = []
        for j, s in enumerate(breaks):
            v = math.sqrt(
                max(0, float(v0 * v0) + float(v1 * v1 - v0 * v0) * (s / float(length)))
            )
            seconds = (
                0
                if j == 0
                else float(travel)
                if j == len(breaks) - 1
                else 2 * s / (float(v0) + v)
            )
            knots.append(
                {
                    "xyz_m": polyline[j],
                    "s_m": s,
                    "seconds": float(instant) + seconds,
                    "v_m_s": v,
                }
            )
        rows.append(
            {
                "id": key,
                "knots": knots,
                "locked": leg["locked"],
                "start_frame": math.ceil(instant * fps),
                "arrive_frame": actual,
                "delta_frames": actual - expected,
                "release_frame": math.ceil(leave * fps),
                "hold_until_frame": math.ceil((arrival + dwell) * fps),
                "audio_sample": math.ceil(arrival * hz),
                "camera_frame": actual,
                "exact_seconds": str(arrival),
                "length_m": float(length),
                "acceleration_m_s2": float((v1 - v0) / travel),
            }
        )
        instant = leave
    need(node == ident(d["destination"]) and origin != node, "没有接到指定的终点仓")
    # Never emit a partially changed edit list when a locked cue would move.
    cues = (
        []
        if blocked
        else [
            {
                "id": row["id"],
                "camera_frame": row["camera_frame"],
                "audio_sample": row["audio_sample"],
            }
            for row in rows
            if not row["locked"] and row["delta_frames"]
        ]
    )
    issues = (
        ["锁定段不可移动，整份修改未应用"]
        if blocked
        else ["原到达帧与新线路不符，请确认联动"]
        if misaligned
        else []
    )
    return outcome(
        issues,
        segments=rows,
        blocked=blocked,
        affected=misaligned,
        proposed_cues=cues,
        fps=d["fps"],
        sample_rate=hz,
        last_frame=math.ceil(instant * fps),
        scope="沿折线按恒定切向加速度换算，交接时间独立列出。原时间线只读。",
    )
