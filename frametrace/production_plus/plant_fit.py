"""Geometry and dimensional screening in mm. Assumptions belong with the result."""

import math
from itertools import combinations

from ..production_lab.industry_common import (
    array,
    check,
    integer,
    number,
    positive,
    rows,
    vector,
    worksheet,
)
from .base import Result, Task


def dot(a, b):
    return math.fsum(x * y for x, y in zip(a, b, strict=True))


def minus(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def at(a, u, t):
    return [x + t * y for x, y in zip(a, u, strict=True)]


def obb(d):
    data = []
    for r in rows(d["boxes"], "id center size yaw", 2, 40, "id"):
        yaw = math.radians(number(r["yaw"], "偏角", -360, 360))
        axes = [
            [math.cos(yaw), math.sin(yaw), 0],
            [-math.sin(yaw), math.cos(yaw), 0],
            [0, 0, 1],
        ]
        data.append(
            (
                r["id"],
                vector(r["center"]),
                [positive(x) / 2 for x in vector(r["size"])],
                axes,
            )
        )
    pairs = []
    for (ia, a, s, u), (ib, b, t, v) in combinations(data, 2):

        def projection(h, axes, w):
            return sum(k * abs(dot(e, w)) for k, e in zip(h, axes, strict=True))

        gaps = [
            abs(dot(minus(a, b), w)) - projection(s, u, w) - projection(t, v, w)
            for w in u + v[:2]
        ]
        gap = max(gaps)
        status = "分离" if gap > 1e-8 else "相交" if gap < -1e-8 else "接触"
        pairs.append(
            [ia, ib, status, gap, ["A.X", "A.Y", "Z", "B.X", "B.Y"][gaps.index(gap)]]
        )
    clash = sum(r[2] == "相交" for r in pairs)
    return Result(
        f"{clash} 对盒体内部相交",
        {"pairs": pairs, "clashes": clash},
        ["仅支持绕 Z 旋转。正值为分离轴投影间隙，不能当作空间最短距离。"],
        {"pairs.csv": worksheet(["甲", "乙", "关系", "最大投影间隙 mm", "轴"], pairs)},
    )


def sweep(d):
    radius = positive(d["arm"])
    pin = positive(d["radius"])
    hits = []
    for r in rows(d["stops"], "id xy radius", key="id"):
        x, y = vector(r["xy"], 2)
        b = math.hypot(x, y)
        size = pin + positive(r["radius"])
        a = math.degrees(math.atan2(y, x)) % 360
        if size >= radius + b:
            spans = [[0, 360]]
        elif size < abs(radius - b):
            spans = []
        else:
            c = (radius**2 + b * b - size**2) / (2 * radius * b)
            half = math.degrees(math.acos(max(-1, min(c, 1))))
            spans = [
                [max(a - half + i, 0), min(a + half + i, 360)]
                for i in (-360, 0, 360)
                if a + half + i >= 0 and a - half + i <= 360
            ]
        hits.append(
            {"id": r["id"], "closed_deg": spans, "min_gap_mm": abs(radius - b) - size}
        )
    return Result(
        f"整圈触及 {sum(bool(x['closed_deg']) for x in hits)} 处挡块",
        {"stops": hits},
        ["从正 X 逆时针，0° 和 360° 是同一位置。包含相切点，只计销头圆盘。"],
    )


def capsule(d):
    def segment(pair):
        a, b = [vector(v) for v in array(pair, "端点", 2, 2)]
        check(math.dist(a, b) > 1e-6, "线段退化")
        return a, minus(b, a)

    a, u = segment(d["first"])
    b, v = segment(d["second"])
    w = minus(a, b)
    uu, uv, vv, uw, vw = dot(u, u), dot(u, v), dot(v, v), dot(u, w), dot(v, w)

    def clamp(x):
        return min(1, max(0, x))

    candidates = [(s, clamp((vw + s * uv) / vv)) for s in (0, 1)] + [
        (clamp((t * uv - uw) / uu), t) for t in (0, 1)
    ]

    def cross(p, q):
        return [
            p[1] * q[2] - p[2] * q[1],
            p[2] * q[0] - p[0] * q[2],
            p[0] * q[1] - p[1] * q[0],
        ]

    normal = cross(u, v)
    det = dot(normal, normal)
    if det > 0:
        s = dot(cross(v, w), normal) / det
        t = dot(cross(u, w), normal) / det
        if 0 <= s <= 1 and 0 <= t <= 1:
            candidates.append((s, t))
    x, y = min(
        ((at(a, u, s), at(b, v, t)) for s, t in candidates), key=lambda p: math.dist(*p)
    )
    gap = math.dist(x, y) - positive(d["ra"]) - positive(d["rb"])
    return Result(
        f"两段圆头包络净距 {gap:.5g} mm",
        {"closest_mm": [x, y], "gap_mm": gap},
        ["按两端半球封闭的胶囊体计算，负值表示包络重叠。"],
    )


def moving(d):
    parts = []
    for r in rows(d["moves"], "id start end radius", 2, 32, "id"):
        a = vector(r["start"])
        parts.append((r["id"], a, minus(vector(r["end"]), a), positive(r["radius"])))
    seconds = positive(d["seconds"])
    events = []
    for (i, a, u, ra), (j, b, v, rb) in combinations(parts, 2):
        w = minus(a, b)
        h = minus(u, v)
        speed2 = dot(h, h)
        peak = -dot(w, h) / speed2 if speed2 else 0
        nearest = at(w, h, peak)
        r2 = (ra + rb) ** 2 - dot(nearest, nearest)
        if r2 >= 0:
            width = math.sqrt(r2 / speed2) if speed2 else 1
            start, end = max(0, peak - width), min(1, peak + width)
            if start <= end:
                events.append([i, j, start * seconds, end * seconds])
    events.sort(key=lambda row: row[2])
    return Result(
        f"同步运动共 {len(events)} 对触及",
        {"contact_s": events},
        ["同一时段匀速直线运动，入、离时刻含相切。"],
        {"contact.csv": worksheet(["甲", "乙", "进入 s", "离开 s"], events)},
    )


def grading(d):
    lo, hi = vector(d["clearance"], 2)
    check(0 <= lo <= hi, "直径间隙区间错误")

    def dims(key):
        return {
            r["id"]: positive(r["diameter"])
            for r in rows(d[key], "id diameter", most=80, key="id")
        }

    pins, holes = dims("pins"), dims("holes")
    edges = {
        k: [j for j, h in holes.items() if lo - 1e-9 <= h - p <= hi + 1e-9]
        for k, p in pins.items()
    }
    used = {}

    def assign(k, seen):
        for j in edges[k]:
            if j not in seen:
                seen.add(j)
                if j not in used or assign(used[j], seen):
                    used[j] = k
                    return True
        return False

    for k in pins:
        assign(k, set())
    pairs = [[p, h, holes[h] - pins[p]] for h, p in used.items()]
    return Result(
        f"最多配对 {len(pairs)} 组",
        {
            "pairs": pairs,
            "unused_pins": [k for k in pins if k not in used.values()],
            "unused_holes": [h for h in holes if h not in used],
        },
        ["仅按实测直径选配，每件限用一次，未计测量不确定度。"],
        {"match.csv": worksheet(["销", "孔", "直径差 mm"], pairs)},
    )


def shim(d):
    gap = integer(d["gap"], "当前余隙", 1, 20000)
    target = integer(d["target"], "目标余隙", 0, gap)
    stock = rows(d["stock"], "id um", most=35, key="id")
    states = {0: ()}
    for row in stock:
        thickness = integer(row["um"], "厚度", 1, 20000)
        for s, comb in tuple(states.items()):
            n = s + thickness
            value = comb + (row["id"],)
            if n <= gap and (n not in states or len(value) < len(states[n])):
                states[n] = value
    size = min(states, key=lambda s: (abs(gap - s - target), len(states[s]), s))
    return Result(
        f"选取 {len(states[size])} 片，剩余 {gap - size} μm",
        {
            "ids": list(states[size]),
            "filled_um": size,
            "residual_um": gap - size,
            "error_um": gap - size - target,
        },
        ["仅按整数标称厚度。等误差先少片，再优先保留较大间隙。"],
    )


def stations(d):
    samples = []
    last = None
    for r in rows(d["sections"], "z offset bore shaft", least=2):
        z = number(r["z"])
        check(last is None or z > last, "截面位置须递增")
        last = z
        eccentric = math.hypot(*vector(r["offset"], 2))
        samples.append(
            [z, eccentric, (positive(r["bore"]) - positive(r["shaft"])) / 2 - eccentric]
        )
    worst = min(samples, key=lambda s: s[2])
    return Result(
        f"最小径向余隙 {worst[2]:.6g} mm，位于 Z={worst[0]:g} mm",
        {"sections": samples, "critical_z_mm": worst[0], "min_gap_mm": worst[2]},
        ["假设每一截面为圆，相邻截面的偏心向量和直径均线性变化。"],
        {"radial.csv": worksheet(["Z mm", "偏心 mm", "最小径向余隙 mm"], samples)},
    )


def position(d):
    low, high = vector(d["limits"], 2)
    check(0 < low <= high, "孔径界限错误")
    tolerance = number(d["zone"], "直径公差带", 0)
    out = []
    for r in rows(d["holes"], "id basic measured diameter", key="id"):
        dia = positive(r["diameter"])
        deviation = 2 * math.dist(vector(r["basic"], 2), vector(r["measured"], 2))
        allowance = tolerance + dia - low if low <= dia <= high else None
        out.append(
            [
                r["id"],
                deviation,
                allowance,
                "孔径越界"
                if allowance is None
                else "位置越界"
                if deviation > allowance + 1e-9
                else "范围内",
            ]
        )
    return Result(
        f"需复核 {sum(r[3] != '范围内' for r in out)} 孔",
        {"holes": out},
        ["只演示内孔给定的最大实体条件及固定基准，忽略孔形和轴线倾斜。"],
        {
            "position.csv": worksheet(
                ["孔", "位置直径偏差 mm", "含补偿限值 mm", "状态"], out
            )
        },
    )


def runout(d):
    samples = [number(x) for x in array(d["readings"], "读数", 4, 720)]
    n = len(samples)
    angles = [2 * math.pi * i / n for i in range(n)]
    mean = math.fsum(samples) / n
    c, s = [
        2
        * math.fsum((x - mean) * fn(a) for a, x in zip(angles, samples, strict=True))
        / n
        for fn in (math.cos, math.sin)
    ]
    rest = [
        x - mean - c * math.cos(a) - s * math.sin(a)
        for a, x in zip(angles, samples, strict=True)
    ]
    amp = math.hypot(c, s)
    return Result(
        f"一阶幅值 {amp:.6g} μm",
        {
            "raw_range_um": max(samples) - min(samples),
            "amplitude_um": amp,
            "peak_deg": math.degrees(math.atan2(s, c)) % 360 if amp > 1e-10 else None,
            "residual_range_um": max(rest) - min(rest),
        },
        ["每圈等角采样，首尾不重复。一阶分量可能有多个来源。"],
        {
            "harmonic.csv": worksheet(
                ["角度 °", "原值 μm", "残差 μm"],
                [[360 * i / n, x, rest[i]] for i, x in enumerate(samples)],
            )
        },
    )


def plane(d):
    pts = [vector(p) for p in array(d["xyz"], "测点", 3)]
    x0, y0, z0 = [math.fsum(axis) / len(pts) for axis in zip(*pts)]
    x, y, z = zip(*[(x - x0, y - y0, z - z0) for x, y, z in pts])
    xx, yy, xy, xz, yz = dot(x, x), dot(y, y), dot(x, y), dot(x, z), dot(y, z)
    det = xx * yy - xy * xy
    check(det > 1e-12 * xx * yy, "XY 测点共线或过近")
    a, b = (xz * yy - yz * xy) / det, (yz * xx - xz * xy) / det
    c = z0 - a * x0 - b * y0
    errors = [z - a * x - b * y - c for x, y, z in pts]
    spread = (max(errors) - min(errors)) / math.hypot(1, a, b)
    return Result(
        f"拟合平面法向残差跨度 {spread:.6g} mm",
        {
            "z_coefficients": [a, b, c],
            "normal_spread_mm": spread,
            "z_errors_mm": errors,
        },
        ["最小化 Z 方向残差平方和，结果受测点分布影响，不作最小区域平面度判定。"],
    )


def features():
    return [
        Task(
            261,
            "偏转箱体分离轴检查",
            "逐对投影绕 Z 偏转的箱体并区分接触、穿入与分离",
            {
                "boxes": (
                    "编号、中心 XYZ、尺寸 mm 与绕 Z 偏角 °",
                    [
                        {"id": "A", "center": [0, 0, 0], "size": [10, 4, 6], "yaw": 0},
                        {"id": "B", "center": [6, 0, 0], "size": [10, 4, 6], "yaw": 90},
                    ],
                )
            },
            obb,
            "五个轴投影区间都相交时识别穿入",
            "零尺寸拒绝",
        ),
        Task(
            262,
            "回转销整圈避让角",
            "解析求圆销随转臂绕原点旋转触及挡块的闭区间",
            {
                "arm": ("轴心至销心 mm", 10),
                "radius": ("销半径 mm", 2),
                "stops": (
                    "挡块中心和半径 mm",
                    [{"id": "挡块", "xy": [10, 0], "radius": 8}],
                ),
            },
            sweep,
            "跨越零度的区间分开列示",
            "负半径拒绝",
        ),
        Task(
            263,
            "圆头杆件空间净距",
            "求两根有限长杆件轴线最近点并扣除半径",
            {
                "first": ("甲杆轴线端点 mm", [[0, 0, 0], [10, 0, 0]]),
                "second": ("乙杆轴线端点 mm", [[5, -5, 4], [5, 5, 4]]),
                "ra": ("甲半径 mm", 1),
                "rb": ("乙半径 mm", 2),
            },
            capsule,
            "比较内部垂足与端点边界解",
            "零长度拒绝",
        ),
        Task(
            264,
            "同步球体接触时段",
            "逐对计算匀速移动球体第一次接触与离开时刻",
            {
                "moves": (
                    "编号、起终球心 XYZ 和半径 mm",
                    [
                        {
                            "id": "甲",
                            "start": [0, 0, 0],
                            "end": [10, 0, 0],
                            "radius": 1,
                        },
                        {
                            "id": "乙",
                            "start": [10, 0, 0],
                            "end": [0, 0, 0],
                            "radius": 1,
                        },
                    ],
                ),
                "seconds": ("共同历时 s", 10),
            },
            moving,
            "以相对速度求解并截取共同运行时段",
            "时长为零拒绝",
        ),
        Task(
            265,
            "散件孔销最大选配",
            "按实测直径差搜索最多可用孔销组合",
            {
                "clearance": ("直径差范围 mm", [0, 0.2]),
                "pins": (
                    "销号与直径 mm",
                    [{"id": "P1", "diameter": 10}, {"id": "P2", "diameter": 10.1}],
                ),
                "holes": (
                    "孔号与直径 mm",
                    [{"id": "H1", "diameter": 10.2}, {"id": "H2", "diameter": 10}],
                ),
            },
            grading,
            "必要时重新分配已有组合提高配对数",
            "同类标识重用拒绝",
        ),
        Task(
            266,
            "实库存垫片组合",
            "枚举可达厚度并选取最接近目标的实物组合",
            {
                "gap": ("初始间隙 μm", 600),
                "target": ("希望保留 μm", 115),
                "stock": (
                    "单片标识与厚度 μm",
                    [
                        {"id": "A", "um": 290},
                        {"id": "B", "um": 200},
                        {"id": "C", "um": 400},
                    ],
                ),
            },
            shim,
            "单片限用一次且总厚度不超过初始间隙",
            "目标大于初始间隙拒绝",
        ),
        Task(
            267,
            "沿轴截面余隙",
            "按各截面实测偏心向量与孔轴直径寻找最小净空",
            {
                "sections": (
                    "Z、偏心向量与两直径 mm",
                    [
                        {"z": 0, "offset": [0, 0], "bore": 20, "shaft": 19},
                        {"z": 40, "offset": [0.3, 0.4], "bore": 20, "shaft": 19.2},
                    ],
                )
            },
            stations,
            "偏心量抵减径向余量，保留负值",
            "截面次序倒置拒绝",
        ),
        Task(
            268,
            "孔位置补偿复算",
            "根据最小允许孔径增加直径位置带并单列尺寸异常",
            {
                "limits": ("孔径上下界 mm", [10, 10.2]),
                "zone": ("初始位置带直径 mm", 0.1),
                "holes": (
                    "理论中心、实测中心与实测孔径 mm",
                    [
                        {
                            "id": "D1",
                            "basic": [0, 0],
                            "measured": [0.06, 0.08],
                            "diameter": 10.1,
                        }
                    ],
                ),
            },
            position,
            "径向偏移乘二后比较，孔径越界不给补偿",
            "孔径上下界倒置拒绝",
        ),
        Task(
            269,
            "整圈读数一阶分解",
            "分离等角采样的一阶正弦波与剩余波形",
            {"readings": ("自零度起逆时针读数 μm", [13, 14, 7, 6])},
            runout,
            "保留原始极差、一阶相位及去均值残差",
            "少于四个测点拒绝",
        ),
        Task(
            270,
            "基准面点云拟合",
            "拟合 Z=aX+bY+c 并将竖直残差跨度投影到法向",
            {
                "xyz": (
                    "同一基准下的 XYZ mm",
                    [[0, 0, 2], [10, 0, 3], [0, 10, 4], [10, 10, 5]],
                )
            },
            plane,
            "分别报告系数和逐点残差",
            "共线的 XY 测点拒绝",
        ),
    ]
