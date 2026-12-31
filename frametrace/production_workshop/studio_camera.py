"""Camera rails, orientation, image formation and glTF 2.0 exchange in metres."""

import base64
import itertools
import math
import struct

from ..production_lab.post_base import (
    binary_json,
    csv_bytes,
    packet,
    real,
    require,
    schema,
    seq,
    whole,
)
from ..production_lab.post_cut import FPS
from .base import Result, Task


def xyz(row):
    return [real(x, -1e5, 1e5) for x in seq(row, 3, 3)]


def frames(d):
    return whole(d["fps"], 1, 240)


def rail(d):
    keys = []
    fps = frames(d)
    for r in schema(d["keys"], "frame p v", 2, 120):
        n = whole(r["frame"], 0, 6000)
        require(n > keys[-1][0] if keys else n == 0, "首帧必须是零，后续关键帧须递增")
        keys.append((n, xyz(r["p"]), xyz(r["v"])))
    positions = []
    for (a, left, lv), (b, right, rv) in itertools.pairwise(keys):
        dt = (b - a) / fps
        for i in range(b - a):
            t = i / (b - a)
            positions.append(
                [
                    x * (1 + 2 * t) * (1 - t) ** 2
                    + u * dt * t * (1 - t) ** 2
                    + y * t * t * (3 - 2 * t)
                    + v * dt * t * t * (t - 1)
                    for x, y, u, v in zip(left, right, lv, rv, strict=True)
                ]
            )
    positions.append(keys[-1][1])
    length = math.fsum(math.dist(a, b) for a, b in itertools.pairwise(positions))
    return Result(
        f"逐帧轨迹 {length:.3f} m · {len(positions)} 帧",
        {
            "positions": positions,
            "length_m": length,
            "duration_s": keys[-1][0] / fps,
            "fps": fps,
        },
        files={
            "rail.csv": csv_bytes(
                ["frame", "x", "y", "z"], [[i, *p] for i, p in enumerate(positions)]
            )
        },
    )


def unit(row):
    v = [real(x, -1e4, 1e4) for x in seq(row, 4, 4)]
    mag = math.hypot(*v)
    require(mag > 1e-8, "零长度四元数不能表示旋转")
    return [x / mag for x in v]


def slerp(d):
    a, b = unit(d["a"]), unit(d["b"])
    cos = math.sumprod(a, b)
    if cos < 0:
        cos = -cos
        b = [-x for x in b]
    angle = math.acos(min(1.0, cos))
    n = whole(d["steps"], 1, 6000)
    rotations = []
    for i in range(n + 1):
        t = i / n
        x, y = (
            (1 - t, t)
            if angle < 1e-6
            else (math.sin(angle * (1 - t)), math.sin(angle * t))
        )
        rotations.append(unit([x * l + y * r for l, r in zip(a, b, strict=True)]))
    return packet(
        f"最短旋转 {math.degrees(2 * angle):.2f}°",
        "slerp",
        {"degrees": math.degrees(2 * angle), "rotations": rotations},
    )


def fov(d):
    return math.radians(real(d["fov"], 1, 175))


def frustum(d):
    k = math.tan(fov(d) / 2)
    aspect = real(d["aspect"], 0.1, 10)
    n = real(d["near"], 0.001)
    f = real(d["far"], n + 0.001)
    rows = []
    for p in seq(d["points"]):
        x, y, z = xyz(p)
        mask = [
            label
            for label, ok in (
                ("near", z < n),
                ("far", z > f),
                ("horizontal", abs(x) > k * z * aspect + 1e-10),
                ("vertical", abs(y) > k * z + 1e-10),
            )
            if ok
        ]
        rows.append(mask)
    count = sum(bool(r) for r in rows)
    return packet(
        f"有 {count} 个点越出视锥", "outside", {"masks": rows, "outside": count}
    )


def pan(d):
    # Rotate the entrance pupil offset around (0,0) and negate the displacement.
    x, z = [real(v, -5000, 5000) for v in seq(d["offset"], 2, 2)]
    rows = []
    for angle in seq(d["degrees"]):
        a = math.radians(real(angle, -360, 360))
        rows.append(
            [
                angle,
                x - x * math.cos(a) - z * math.sin(a),
                z + x * math.sin(a) - z * math.cos(a),
            ]
        )
    return Result(
        f"保持入瞳不动，最大补偿 {max(math.hypot(*r[1:]) for r in rows):.2f} mm",
        {"rows": rows},
        files={"pivot.csv": csv_bytes(["yaw_deg", "x_mm", "z_mm"], rows)},
    )


def dof(d):
    f = real(d["lens"], 1, 2000)
    s = real(d["focus"], f + 0.1, 1e8)
    diameter = real(d["coc"], 0.0001, 1)
    k = f * f / (real(d["aperture"], 0.5, 128) * diameter)
    near = s * k / (k + s - f)
    far = s * k / (k - (s - f)) if k > s - f else None
    return packet(
        f"薄透镜近界 {near:.1f} mm，远界 "
        + ("无穷远" if far is None else f"{far:.1f} mm"),
        "depth",
        {"near": near, "far": far, "hyperfocal": k + f},
    )


def zoom(d):
    start = real(d["start"], 1, 5000)
    stop = real(d["stop"], 1, 5000)
    n = whole(d["steps"], 1, 6000)
    ratio = stop / start
    rows = [[i, start * ratio ** (i / n)] for i in range(n + 1)]
    return Result(
        f"每帧倍率 {ratio ** (1 / n):.6f}",
        {"factor": ratio ** (1 / n), "lens_mm": [v for _, v in rows]},
        files={"lens.csv": csv_bytes(["frame", "mm"], rows)},
    )


def follow(d):
    path = [xyz(v) for v in seq(d["positions"], 2, 6001)]
    step = real(d["speed"], 1e-4, 1e5) / frames(d)
    points = [path[0]]
    errors = [0.0]
    for target in path[1:]:
        last = points[-1]
        dist = math.dist(target, last)
        points.append(
            [x + (y - x) * step / dist for x, y in zip(last, target, strict=True)]
            if dist > step
            else target
        )
        errors.append(max(0, dist - step))
    return packet(
        f"最大跟随差 {max(errors):.3f} m",
        "follow",
        {"positions": points, "lag_m": errors, "fps": frames(d)},
    )


def jerk(d):
    pts = [xyz(v) for v in seq(d["positions"], 4, 6001)]
    fps = frames(d)
    ceiling = real(d["limit"], 0, 1e9)
    for _ in range(3):
        pts = [
            [fps * (y - x) for x, y in zip(a, b, strict=True)]
            for a, b in itertools.pairwise(pts)
        ]
    norms = [math.hypot(*p) for p in pts]
    events = [i + 3 for i, v in enumerate(norms) if v > ceiling]
    return Result(
        f"后向三阶差分超限 {len(events)} 帧",
        {"events": events, "peak": max(norms)},
        files={"jerk.csv": csv_bytes(["frame", "jerk_m_s3"], enumerate(norms, 3))},
    )


def warp(d):
    a, b, c, e = [real(k, -5, 5) for k in seq(d["coeff"], 4, 4)]
    rows = []
    for p in seq(d["points"]):
        x, y = [real(v, -2, 2) for v in seq(p, 2, 2)]
        r = x * x + y * y
        scale = 1 + a * r + b * r * r
        rows.append(
            [
                x,
                y,
                x * scale + 2 * c * x * y + e * (r + 2 * x * x),
                y * scale + c * (r + 2 * y * y) + 2 * e * x * y,
            ]
        )
    return Result(
        f"正向修正 {len(rows)} 个归一化点",
        {"rows": rows},
        files={"lens-map.csv": csv_bytes(["x", "y", "xd", "yd"], rows)},
    )


def gltf(d):
    positions = [xyz(v) for v in seq(d["positions"], 2, 6001)]
    fps = frames(d)
    times = [i / fps for i in range(len(positions))]
    raw = struct.pack(f"<{len(times) * 4}f", *times, *(x for p in positions for x in p))
    unpacked = struct.unpack(f"<{len(times) * 4}f", raw)
    tail = unpacked[len(times) :]
    bounds = [tail[i::3] for i in range(3)]
    doc = {
        "asset": {"version": "2.0", "generator": "FrameTrace"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Rail", "camera": 0, "translation": positions[0]}],
        "cameras": [
            {"type": "perspective", "perspective": {"yfov": fov(d), "znear": 0.01}}
        ],
        "animations": [
            {
                "samplers": [{"input": 0, "output": 1, "interpolation": "LINEAR"}],
                "channels": [
                    {"sampler": 0, "target": {"node": 0, "path": "translation"}}
                ],
            }
        ],
        "buffers": [
            {
                "uri": "data:application/octet-stream;base64,"
                + base64.b64encode(raw).decode(),
                "byteLength": len(raw),
            }
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": 4 * len(times)},
            {"buffer": 0, "byteOffset": 4 * len(times), "byteLength": 12 * len(times)},
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "type": "SCALAR",
                "count": len(times),
                "min": [0],
                "max": [unpacked[len(times) - 1]],
            },
            {
                "bufferView": 1,
                "componentType": 5126,
                "type": "VEC3",
                "count": len(times),
                "min": [min(v) for v in bounds],
                "max": [max(v) for v in bounds],
            },
        ],
    }
    return Result(
        f"glTF 动画机位 · {len(times)} 帧",
        {"keys": len(times), "seconds": times[-1]},
        ["Y 向上，镜头朝向 −Z，仅写入平移轨道。"],
        {"rail.gltf": binary_json(doc)},
    )


def features():
    positions = (
        "逐帧坐标 XYZ，单位 m",
        [[0, 0, 5], [0.25, 0, 5], [0.5, 0, 5], [1, 0, 5]],
    )
    field = ("垂直视角 °", 60)
    return [
        Task(
            461,
            "带初末速度的相机轨迹",
            "用三次 Hermite 曲线按帧采样，速度单位 m/s",
            {
                "keys": (
                    "帧号、位置和速度",
                    [
                        {"frame": 0, "p": [0, 0, 5], "v": [0, 0, 0]},
                        {"frame": 48, "p": [10, 0, 5], "v": [0, 0, 0]},
                    ],
                ),
                "fps": FPS,
            },
            rail,
            "中点横移 5 m，历时 2 s",
            "首帧非零拒绝",
        ),
        Task(
            462,
            "姿态球面插值",
            "按最短弧旋转归一化 XYZW 四元数",
            {
                "a": ("起点", [0, 0, 0, 1]),
                "b": ("终点", [0, 1, 0, 0]),
                "steps": ("帧间隔数", 24),
            },
            slerp,
            "中点姿态偏转 90°",
            "零向量拒绝",
        ),
        Task(
            463,
            "逐点视锥裁切检查",
            "按相机空间正 Z 深度列出出框方向",
            {
                "points": ("相机坐标 m", [[0, 0, 2], [9, 0, 3]]),
                "near": ("近裁面 m", 0.1),
                "far": ("远裁面 m", 50),
                "aspect": ("画面宽高比", 16 / 9),
                "fov": field,
            },
            frustum,
            "第二点横向出框",
            "远裁面不在近裁面后拒绝",
        ),
        Task(
            464,
            "全景摇摄入瞳补偿",
            "计算偏轴云台绕 Y 轴转动时保持入瞳固定的位移",
            {
                "offset": ("入瞳 XZ 偏置 mm", [0, 100]),
                "degrees": ("各姿态角度 °", [0, 45, 90]),
            },
            pan,
            "90° 补偿为 −100、100 mm",
            "超出一周拒绝",
        ),
        Task(
            465,
            "镜头景深界限",
            "由弥散圈和对焦距离计算薄透镜清晰范围",
            {
                "lens": ("焦距 mm", 50),
                "focus": ("对焦距离 mm", 5050),
                "aperture": ("光圈值", 5),
                "coc": ("弥散圈 mm", 0.025),
            },
            dof,
            "超焦距 20050 mm，近界 4040 mm",
            "对焦距离不足拒绝",
        ),
        Task(
            466,
            "等倍率光学变焦",
            "固定机位按等比序列写入镜头焦距表",
            {
                "start": ("起始焦距 mm", 25),
                "stop": ("终点焦距 mm", 100),
                "steps": ("帧间隔数", 48),
            },
            zoom,
            "一半时焦距 50 mm",
            "零焦距拒绝",
        ),
        Task(
            467,
            "机位限速跟随",
            "每帧追向目标，输出轨迹和滞后距离",
            {"positions": positions, "fps": FPS, "speed": ("跟随速度上限 m/s", 6)},
            follow,
            "末帧滞后 0.25 m",
            "非正限速拒绝",
        ),
        Task(
            468,
            "运镜冲击帧定位",
            "以均匀帧间隔复算三阶位置差分",
            {"positions": positions, "fps": FPS, "limit": ("加加速度上限 m/s³", 100)},
            jerk,
            "第 3 帧超过阈值",
            "少于四帧拒绝",
        ),
        Task(
            469,
            "镜头畸变点映射",
            "按径向与切向系数投射归一化标记点",
            {
                "coeff": ("k1、k2、p1、p2", [0.1, 0, 0, 0]),
                "points": ("归一化坐标", [[0, 0], [1, 0]]),
            },
            warp,
            "中心不动，右侧点推至 1.1",
            "系数缺项拒绝",
        ),
        Task(
            470,
            "轨迹交接 glTF 相机",
            "将等间隔位置写入自包含透视相机动画",
            {"positions": positions, "fps": FPS, "fov": field},
            gltf,
            "四个键，末键时间 0.125 秒",
            "仅一个机位样本拒绝",
        ),
    ]
