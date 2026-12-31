"""Right-handed camera studies in mm. +X right, +Y up, forward -Z."""

import math
from bisect import bisect_right
from itertools import pairwise

from .core import Result
from .post_base import card, csv_bytes, packet, real, require, schema, seq, whole

N = ("取样帧数（含首尾）", 49)
ORIGIN = ("目标点 XYZ（毫米）", [0, 0, 0])
POSES = (
    "右手系 Y 向上，单位毫米",
    [
        {"frame": 0, "eye": [0, 0, 3000], "target": [0, 0, 0], "lens": 35},
        {"frame": 48, "eye": [1500, 200, 2000], "target": [0, 0, 0], "lens": 50},
    ],
)


def v3(x):
    return [real(n) for n in seq(x, 3, 3)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def sub(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def cross(a, b):
    x, y, z = a
    r, s, t = b
    return [y * t - z * s, z * r - x * t, x * s - y * r]


def unit(v):
    n = math.hypot(*v)
    require(n > 1e-8, "视线重合、垂直或距离过小，无法确定相机姿态")
    return [i / n for i in v]


def axes(eye, target):
    forward = unit(sub(target, eye))
    right = unit(cross(forward, [0, 1, 0]))
    return right, cross(right, forward), forward


def poses(items):
    last = -1
    for p in schema(items, "frame eye target lens"):
        f = whole(p["frame"], last + 1)
        e, t = v3(p["eye"]), v3(p["target"])
        axes(e, t)
        yield f, e, t, real(p["lens"], 1, 2000, "焦距")
        last = f


def samples(d):
    n = whole(d["frames"], 2, 10000)
    return ((i, i / (n - 1)) for i in range(n))


def study(label, slug, columns, rows, **extra):
    data = dict(
        samples=len(rows),
        columns=columns.split(),
        first=rows[0],
        last=rows[-1],
        **extra,
    )
    return Result(label, data, [], {slug + ".csv": csv_bytes(data["columns"], rows)})


def orbit(d):
    x, y, z = v3(d["target"])
    r = real(d["radius"], 1)
    a0 = real(d["start"], -360, 360)
    arc = real(d["arc"], -720, 720)
    require(abs(arc) > 1e-5, "环绕角度不能为零")
    h = real(d["rise"])
    rows = []
    for i, u in samples(d):
        s = u**3 * (10 + u * (-15 + 6 * u))
        a = math.radians(a0 + arc * s)
        rows.append([i, x + r * math.sin(a), y + h * s, z + r * math.cos(a), x, y, z])
    return study(
        "生成五次缓入缓出的环绕升降轨迹",
        "orbit",
        "frame x_mm y_mm z_mm target_x target_y target_z",
        rows,
    )


def path(d):
    points = [v3(v) for v in seq(d["path"], 2, 500)]
    offsets = [0.0]
    for a, b in pairwise(points):
        segment = math.dist(a, b)
        require(segment > 1e-5, "相邻控制点不可重合")
        offsets.append(offsets[-1] + segment)
    rows = []
    for i, t in samples(d):
        distance = t * offsets[-1]
        idx = min(len(points) - 2, bisect_right(offsets, distance) - 1)
        u = (distance - offsets[idx]) / (offsets[idx + 1] - offsets[idx])
        rows.append(
            [
                i,
                *[
                    a + (b - a) * u
                    for a, b in zip(points[idx], points[idx + 1], strict=True)
                ],
                distance,
            ]
        )
    return study(
        "按轨道累计弧长等距取样，折点处转向不平滑",
        "rail",
        "frame x_mm y_mm z_mm distance_mm",
        rows,
        length_mm=offsets[-1],
    )


def yaw(d):
    poses = schema(d["keys"], "frame yaw pitch", 2)
    rows = []
    current = real(poses[0]["yaw"], -360, 360)
    for a, b in pairwise(poses):
        start = whole(a["frame"])
        stop = whole(b["frame"], start + 1)
        require(stop - poses[0]["frame"] <= 9999, "取样跨度超过 10000 帧")
        right = real(b["yaw"], -360, 360)
        delta = (right - current + 180) % 360 - 180
        require(abs(delta) != 180, "恰好 180° 时方向有歧义，请增加中间帧")
        p0, p1 = (real(r["pitch"], -89.99, 89.99) for r in (a, b))
        for frame in range(start, stop):
            t = (frame - start) / (stop - start)
            rows.append([frame, current + t * delta, p0 + t * (p1 - p0)])
        current += delta
    rows.append([stop, current, p1])
    return study(
        "已展开跨 ±180° 的偏航角", "orientation", "frame yaw_deg pitch_deg", rows
    )


def dolly(d):
    z0 = real(d["near"], 1)
    z1 = real(d["far"], 1)
    require(z0 != z1, "物距没有变化")
    f0 = real(d["lens"], 1, 2000)
    low = real(d["min_lens"], 1, 2000)
    high = real(d["max_lens"], low, 2000)
    rows = []
    for i, t in samples(d):
        z = z0 + (z1 - z0) * t
        f = f0 * z / z0
        require(low <= f <= high, "所需焦距超出镜头范围")
        rows.append([i, z, f])
    return study(
        "针孔投影下保持正对相机的主体平面画幅占比",
        "dolly",
        "frame distance_mm lens_mm",
        rows,
    )


def focus(d):
    a, b = (real(d[k], 1) for k in ("start", "stop"))
    require(a != b, "起止焦面相同")
    rows = []
    for i, t in samples(d):
        u = t * t * (3 - 2 * t)
        power = 1000 * ((1 - u) / a + u / b)
        rows.append([i, 1000 / power, power])
    return study("按屈光度平滑切换焦面", "focus", "frame focus_mm diopter", rows)


def project(d):
    width = whole(d["width"], 16, 16384)
    height = whole(d["height"], 16, 16384)
    scale = width / real(d["sensor"], 1, 500)
    point = v3(d["point"])
    rows = []
    hidden = 0
    for i, e, t, lens in poses(d["poses"]):
        r, u, f = axes(e, t)
        p = sub(point, e)
        z = dot(p, f)
        if z <= 1e-5:
            rows.append([i, "", "", z, "behind"])
            hidden += 1
            continue
        x = width / 2 + scale * lens * dot(p, r) / z
        y = height / 2 - scale * lens * dot(p, u) / z
        visible = 0 <= x < width and 0 <= y < height
        hidden += int(not visible)
        rows.append([i, x, y, z, "inside" if visible else "outside"])
    return study(
        "按方形像素投影标注，未计算模型遮挡",
        "projection",
        "frame x_px y_px depth_mm state",
        rows,
        outside=hidden,
    )


def smooth(d):
    points = [v3(p) for p in seq(d["positions"], 3, 10000)]
    k = whole(d["radius"], 1, min(60, (len(points) - 1) // 2))
    rows = []
    for i, point in enumerate(points):
        w = min(k, i, len(points) - i - 1)
        span = points[i - w : i + w + 1]
        center = [
            sum((1 + w - abs(j - w)) * p[axis] for j, p in enumerate(span))
            / (w + 1) ** 2
            for axis in range(3)
        ]
        rows.append([i, *center, math.dist(center, point)])
    return study(
        "对称三角窗平滑位置并保留端点",
        "smooth",
        "frame x_mm y_mm z_mm change_mm",
        rows,
        max_correction_mm=max(p[-1] for p in rows),
    )


def compress(d):
    points = [v3(p) for p in seq(d["positions"], 2, 1200)]
    eps = real(d["tolerance"], 0, 1e5)
    todo = [(0, len(points) - 1)]
    keep = {0, len(points) - 1}
    error = 0
    while todo:
        a, b = todo.pop()
        if b <= a + 1:
            continue
        width = b - a
        drift = 0
        for i in range(a + 1, b):
            t = (i - a) / width
            value = math.dist(
                points[i],
                [
                    (1 - t) * x + t * y
                    for x, y in zip(points[a], points[b], strict=True)
                ],
            )
            if value > drift:
                drift, split = value, i
        if drift > eps:
            keep.add(split)
            todo.extend([(a, split), (split, b)])
        else:
            error = max(error, drift)
    return study(
        "线性补帧满足原始采样点误差限制",
        "keys",
        "frame x_mm y_mm z_mm",
        [[i, *points[i]] for i in sorted(keep)],
        measured_mm=error,
        removed=len(points) - len(keep),
    )


def ue_camera(d):
    shift = v3(d["origin"])
    rows = []

    def ue(p):
        x, y, z = p
        return [-z / 10 + shift[0], x / 10 + shift[1], y / 10 + shift[2]]

    for i, e, t, lens in poses(d["poses"]):
        eye, at = ue(e), ue(t)
        x, y, z = sub(at, eye)
        rows.append(
            [
                i,
                *eye,
                *at,
                math.degrees(math.atan2(y, x)),
                math.degrees(math.atan2(z, math.hypot(x, y))),
                0,
                lens,
            ]
        )
    return study(
        "离线输出 UE 厘米坐标，未调用引擎",
        "ue_camera",
        "frame x_cm y_cm z_cm target_x target_y target_z yaw_deg pitch_deg roll_deg lens_mm",
        rows,
        engine_run=False,
    )


def blender(d):
    result = []

    # World axis map (x,y,z) -> (x,-z,y). Blender camera looks down local -Z.
    def orient(v):
        x, y, z = v
        return x, -z, y

    for i, e, t, lens in poses(d["poses"]):
        right, up, forward = axes(e, t)
        matrix = [
            list(row)
            for row in zip(
                orient(right),
                orient(up),
                orient([-x for x in forward]),
                orient([x / 1000 for x in e]),
                strict=True,
            )
        ]
        matrix.append([0, 0, 0, 1])
        result.append({"frame": i, "lens_mm": lens, "matrix_world": matrix})
    return packet(
        "输出 Blender 相机世界矩阵，坐标单位米",
        "camera_matrices",
        {"unit": "m", "poses": result},
    )


def features():
    pos = (
        "逐帧 XYZ（毫米）",
        [[0, 0, 0], [10, 0, 0], [20, 2, 0], [30, 0, 0], [40, 0, 0]],
    )
    return [
        card(
            161,
            "轨道环绕与升降",
            "围绕设备生成首尾静止的三维轨迹",
            {
                "target": ORIGIN,
                "radius": ("半径 mm", 2000),
                "rise": ("升高 mm", 600),
                "start": ("起始角 °", 0),
                "arc": ("扫过角 °", 90),
                "frames": N,
            },
            orbit,
            "半径恒定，末帧升高 600 mm",
            "拒绝零半径和静止扫角",
        ),
        card(
            162,
            "导轨匀速取样",
            "按真实弧长分配非等距折线路段",
            {
                "path": (
                    "轨道点 XYZ（毫米）",
                    [[0, 0, 0], [1000, 0, 0], [1000, 0, -3000]],
                ),
                "frames": N,
            },
            path,
            "首段占总长四分之一",
            "拒绝零长段",
        ),
        card(
            163,
            "摇镜跨界补帧",
            "展开连续偏航角，避免反向绕行",
            {
                "keys": (
                    "角度关键帧",
                    [
                        {"frame": 0, "yaw": 175, "pitch": 0},
                        {"frame": 24, "yaw": -175, "pitch": 15},
                    ],
                )
            },
            yaw,
            "175° 到 −175° 正转 10°",
            "恰好半周时要求中间帧",
        ),
        card(
            164,
            "推轨反向变焦",
            "按主体物距生成焦距联动并检查镜头能力",
            {
                "near": ("初始距离 mm", 2000),
                "far": ("结束距离 mm", 4000),
                "lens": ("初始焦距 mm", 35),
                "min_lens": ("镜头下限 mm", 24),
                "max_lens": ("镜头上限 mm", 85),
                "frames": N,
            },
            dolly,
            "焦距与物距比值恒定",
            "拒绝超出硬件范围的焦距",
        ),
        card(
            165,
            "焦点转移曲线",
            "从近景仪表平滑转到后方设备",
            {
                "start": ("起始对焦距离 mm", 1000),
                "stop": ("结束对焦距离 mm", 3000),
                "frames": N,
            },
            focus,
            "中间帧按屈光度插值为 1.5 m",
            "无穷近或相同焦面时拒绝",
        ),
        card(
            166,
            "标注投影跟踪",
            "将三维点转换到逐帧画布位置，标记出画或背向",
            {
                "poses": POSES,
                "point": ("标注点 XYZ（毫米）", [100, 100, 0]),
                "width": ("宽度 px", 1920),
                "height": ("高度 px", 1080),
                "sensor": ("感光面宽 mm", 36),
            },
            project,
            "视线中心落在画面中心，背向不计算像素",
            "拒绝视线和竖轴平行",
        ),
        card(
            167,
            "导轨抖动修正",
            "对称加权平滑相机位置并量化修正量",
            {"positions": pos, "radius": ("半窗帧数", 1)},
            smooth,
            "保持首尾并降低中间尖峰",
            "样本少于全窗时拒绝",
        ),
        card(
            168,
            "关键帧误差压缩",
            "在给定空间误差下删减冗余位置帧",
            {"positions": pos, "tolerance": ("允许偏差 mm", 2.1)},
            compress,
            "线性重建最大误差不超容差",
            "拒绝负容差和过长轨道",
        ),
        card(
            169,
            "UE 虚拟机位换算",
            "把 Y 向上毫米空间映射到 UE 朝向和世界原点",
            {"poses": POSES, "origin": ("UE 原点偏移 XYZ（厘米）", [0, 0, 0])},
            ue_camera,
            "光轴前向为 UE 的正 X，保留镜头焦距",
            "拒绝机位与目标重合，未运行 UE",
        ),
        card(
            170,
            "Blender 摄影机矩阵",
            "输出无滚转相机 matrix_world 行矩阵供导入",
            {"poses": POSES},
            blender,
            "旋转正交，光轴负 Z 指向目标",
            "拒绝重复帧和零焦距",
        ),
    ]
