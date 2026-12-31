"""121–130. Nominal assembly math in millimetres. No external simulation."""

import math
from decimal import Decimal
from fractions import Fraction

from .core import Feature, Result
from .industry_common import (
    array,
    check,
    frozen,
    graph,
    integer,
    number,
    positive,
    rows,
    text,
    vector,
    worksheet,
)


def minus(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return [y * w - z * v, z * u - x * w, x * v - y * u]


def unit(axis):
    n = math.hypot(*axis)
    check(n >= 1e-8, "方向向量退化")
    return [x / n for x in axis]


def axes(d):
    p, q = map(vector, (d["p"], d["q"]))
    axes_raw = [vector(d[k]) for k in ("u", "v")]
    u, v = map(unit, axes_raw)
    delta = minus(q, p)
    separation = math.hypot(*cross(delta, u))
    normal = cross(u, v)
    n = math.hypot(*normal)
    # Tiny nonzero angles can still describe intersecting infinite lines.
    # Compute the cross product before normalization to retain exact parallelism.
    exact_u, exact_v = ([Fraction(str(x)) for x in a] for a in axes_raw)
    axis = cross(exact_u, exact_v)
    scale = max(map(abs, axis))
    if scale:
        scaled = [x / scale for x in axis]
        diff = [Fraction(str(b)) - Fraction(str(a)) for a, b in zip(p, q, strict=True)]
        distance = float(abs(dot(diff, scaled))) / math.hypot(*scaled)
    else:
        distance = separation
        n = 0
    theta = math.degrees(math.atan2(n, abs(dot(u, v))))
    warnings = []
    if scale and n < 1e-8:
        warnings.append("轴线近乎平行。无限直线最短距不能替代实际装配段的偏心。")
    angle_limit = number(d["angle"], "倾角限值", 0, 90)
    offset_limit = number(d["offset"], "偏心限值", 0)
    if theta > angle_limit or separation > offset_limit:
        warnings.append("基准点偏心或倾角超限")
    return Result(
        f"轴向夹角 {theta:.4g}°，基准点偏心 {separation:.5g} mm",
        {
            "acute_deg": theta,
            "offset_mm": separation,
            "line_gap_mm": distance,
            "along_mm": dot(delta, u),
        },
        warnings,
    )


def phase(d):
    base = [vector(x, 2) for x in array(d["base"], "底座孔", 2, 64)]
    cover = [vector(x, 2) for x in array(d["cover"], "盖板孔", len(base), len(base))]

    def ring(pts):
        check(
            len({tuple(p) for p in pts}) == len(pts)
            and all(math.hypot(*p) > 1e-8 for p in pts),
            "孔重合或存在中心孔",
        )
        return sorted(
            (complex(*p) for p in pts), key=lambda z: math.atan2(z.imag, z.real)
        )

    ref = ring(base)
    src = ring(cover)
    options = []
    for k in range(len(src)):
        alt = src[k:] + src[:k]
        corr = sum(x.conjugate() * y for x, y in zip(alt, ref, strict=True))
        if abs(corr) < 1e-12:
            continue
        rot = corr / abs(corr)
        angle = math.degrees(math.atan2(rot.imag, rot.real))
        errors = [abs(x * rot - y) for x, y in zip(alt, ref, strict=True)]
        options.append((sum(v**2 for v in errors), abs(angle), angle, k, errors))
    check(options, "孔系无法求得旋转")
    best = min(x[0] for x in options)
    _, _, angle, k, errors = min(
        (x for x in options if math.isclose(x[0], best, rel_tol=1e-12, abs_tol=1e-12)),
        key=lambda x: x[1],
    )
    tol = number(d["allowed"], "最大中心差", 0)
    return Result(
        f"建议盖板转角 {angle:.4g}°，最大孔心差 {max(errors):.5g} mm",
        {"rotation_deg": angle, "ordered_shift": k, "errors_mm": errors},
        ["同心刚性匹配超差"] if max(errors) > tol + 1e-9 else [],
    )


def transform(item):
    x, y, z = unit(vector(item["axis"]))
    a = math.radians(number(item["degrees"], "角度", -3600, 3600))
    c, s = math.cos(a), math.sin(a)
    k = 1 - c
    dx, dy, dz = vector(item["shift"])
    return [
        [c + x * x * k, x * y * k - z * s, x * z * k + y * s, dx],
        [x * y * k + z * s, c + y * y * k, y * z * k - x * s, dy],
        [x * z * k - y * s, y * z * k + x * s, c + z * z * k, dz],
        [0, 0, 0, 1],
    ]


def hierarchy(d):
    nodes = {}
    parents = {}
    for line in rows(d["nodes"], "id parent axis degrees shift", most=120, key="id"):
        name = line["id"]
        parents[name] = [] if line["parent"] == "" else [text(line["parent"])]
        nodes[name] = transform(line)
    check(
        sum(not p for p in parents.values()) == 1,
        "需恰好一个根节点，根节点 parent 留空",
    )
    world = []
    for key in graph(nodes, parents):
        if parents[key]:
            parent = nodes[parents[key][0]]
            cols = list(zip(*nodes[key], strict=True))
            nodes[key] = [[dot(row, col) for col in cols] for row in parent]
        world.append({"id": key, "world": nodes[key]})
    return Result(
        f"已合成 {len(nodes)} 个右手系变换",
        {"world": world},
        files={
            "transforms.json": frozen(
                {"unit": "mm", "vectors": "column", "transforms": world}
            )
        },
    )


def swept(d):
    def pairs(x):
        p = vector(x)
        return [Fraction(str(v)) for v in p]

    a, b, c, e, s = [pairs(d[k]) for k in ("amin", "amax", "bmin", "bmax", "move")]
    enter = Fraction(0)
    leave = Fraction(1)
    stationary_touch = False
    for lo, hi, left, right, speed in zip(a, b, c, e, s, strict=True):
        check(lo < hi and left < right, "包围盒须有三个正尺寸")
        if not speed:
            if hi < left or right < lo:
                leave = Fraction(-1)
            stationary_touch |= hi == left or right == lo
            continue
        t, u = sorted(((left - hi) / speed, (right - lo) / speed))
        enter, leave = max(enter, t), min(leave, u)
    hit = enter <= leave
    overlap = enter < leave and not stationary_touch
    state = "存在相交区间" if overlap else ("仅边界接触" if hit else "全程分离")
    return Result(
        state,
        {"interval": [float(enter), float(leave)] if hit else [], "overlap": overlap},
        ["仅限轴对齐长方体匀速平移，代用包围盒相交不能证明异形实体碰撞"],
    )


def fit(d):
    data = []
    for key in ("hole", "shaft"):
        a, b = array(d[key], key, 2, 2)
        check(positive(a) <= positive(b), "极限尺寸倒置")
        data.append([Decimal(str(a)), Decimal(str(b))])
    (low, high), (small, big) = data
    lo, hi = low - big, high - small
    status = "全间隙" if lo > 0 else ("全过盈" if hi < 0 else "可能贴合或过渡")
    return Result(
        f"{status} · 直径差 {lo} 至 {hi} mm",
        {
            "diametral_mm": [float(lo), float(hi)],
            "radial_mm": [float(lo / 2), float(hi / 2)],
            "class": status,
        },
        ["只比较同轴圆柱标称极限尺寸，不核定配合性能"],
    )


def fastener(d):
    def mm(val, label):
        return Decimal(str(positive(val, label)))

    plate = sum(mm(x, "夹层厚") for x in array(d["plates"], "夹层", 1, 32))
    total = mm(d["length"], "螺钉有效长度")
    thread = mm(d["thread"], "螺纹长度")
    check(thread <= total, "螺纹段长超过有效长度")
    depth = mm(d["depth"], "可用孔深")
    pitch = mm(d["pitch"], "螺距")
    reach = total - plate
    overlap = max(0, min(depth, reach) - max(0, reach - thread))
    errors = []
    if reach > depth:
        errors.append("名义伸入量超过可用孔深")
    if reach > thread:
        errors.append("未攻丝杆段进入孔内")
    if not overlap:
        errors.append("无螺纹轴向重叠")
    return Result(
        f"名义重叠长 {overlap:.5g} mm",
        {
            "reach_mm": float(reach),
            "remaining_mm": float(depth - reach),
            "overlap_mm": float(overlap),
            "turns": float(overlap / pitch),
        },
        errors + ["未验证载荷、紧固力或实际可用扣数"],
    )


def travel(d):
    size = Decimal(str(positive(d["width"], "滑块宽度")))
    rail = Decimal(str(positive(d["length"], "导轨长度")))

    def position(value, label):
        return Decimal(str(number(value, label, 0, d["length"])))

    start = position(d["start"], "滑块左端位置")
    check(start + size <= rail, "初始位置已超出导轨")
    left, right = 0, rail - size
    for r in rows(d["obstacles"], "id low high", key="id"):
        lo = position(r["low"], "禁区起点")
        hi = position(r["high"], "禁区终点")
        check(lo < hi, "禁区范围不合法")
        if hi <= start:
            left = max(left, hi)
        elif lo >= start + size:
            right = min(right, lo - size)
        else:
            raise ValueError("初始位置与禁区重叠")
    return Result(
        f"可连续滑移 {right - left:.5g} mm",
        {
            "leftmost_mm": float(left),
            "rightmost_mm": float(right),
            "negative_mm": float(start - left),
            "positive_mm": float(right - start),
        },
        ["仅计直线行程，允许边界接触"],
    )


def crank(d):
    radius = positive(d["radius"], "曲柄半径", 1e5)
    length = positive(d["rod"], "连杆长度", 1e6)
    check(length > radius, "整周运动要求连杆长大于曲柄半径")
    n = integer(d["frames"], "每周采样数", 12, 720)
    speed = number(d["rpm"], "转速", 0.01, 1e5)
    table = []
    for i in range(n + 1):
        a = 2 * math.pi * i / n
        x = radius * math.cos(a)
        y = radius * math.sin(a)
        slide = x + math.sqrt((length - y) * (length + y))
        table.append(
            [
                i,
                60 * i / (n * speed),
                x,
                y,
                slide,
                math.degrees(math.atan2(-y, slide - x)),
            ]
        )
    return Result(
        f"滑块行程 {radius * 2:.5g} mm",
        {"stroke_mm": 2 * radius, "period_s": 60 / speed, "keys": table},
        files={
            "crank.csv": worksheet(
                ["序", "时间 s", "铰点 X", "铰点 Y", "滑块 X", "连杆角 °"], table
            )
        },
    )


def gears(d):
    ratio = Fraction(1)
    speed = number(d["rpm"], "初始转速", -1e5, 1e5)
    table = []
    for r in rows(d["stages"], "driver driven mesh", most=10):
        a, b = [integer(r[k], "齿数", 3, 2000) for k in ("driver", "driven")]
        check(r["mesh"] in ("external", "internal"), "啮合方式限 external 或 internal")
        check(r["mesh"] != "internal" or a != b, "内啮合齿数不能相同")
        ratio *= Fraction(-a if r["mesh"] == "external" else a, b)
        check(abs(speed * ratio) <= 1e9, "转速超过可视化范围")
        table.append({"signed_ratio": str(ratio), "rpm": float(speed * ratio)})
    return Result(
        f"输出转速 {table[-1]['rpm']:.4g} r/min",
        {"stages": table},
        ["固定轴理想运动，前一级从动轮与下一级主动轮同轴，不校核齿形与强度"],
    )


def exploded(d):
    parts = {}
    parents = {}
    for r in rows(d["parts"], "id after vector duration", key="id", most=120):
        key = r["id"]
        req = [text(x) for x in array(r["after"], "前置部件", 0, 119)]
        check(len(req) == len(set(req)), "前置件重复")
        movement = vector(r["vector"])
        check(math.hypot(*movement) > 1e-8, "拆移量不可为零")
        parents[key] = req
        parts[key] = (movement, integer(r["duration"], "运动帧数", 1, 7200))
    finish = {}
    plan = []
    for k in graph(parts, parents):
        start = max((finish[x] for x in parents[k]), default=0)
        movement, n = parts[k]
        finish[k] = start + n
        plan.append(
            {"id": k, "start": start, "end": finish[k], "translation_mm": movement}
        )
    last = max(finish.values())
    reverse = [
        {
            "id": r["id"],
            "start": last - r["end"],
            "end": last - r["start"],
            "translation_mm": [-x for x in r["translation_mm"]],
        }
        for r in reversed(plan)
    ]
    doc = {"end_frame": last, "disassembly": plan, "reassembly": reverse}
    return Result(
        f"拆解与复装各需 {last} 个帧间隔",
        doc,
        ["仅排演示顺序，不验证碰撞、受力或施工可行性"],
        files={"exploded.json": frozen(doc)},
    )


def features():
    return [
        Feature(
            121,
            "轴线对中预检",
            "分别检查参考点偏心和两轴倾角，避免相交轴被判同轴",
            {
                "p": ("基准轴点 mm", [0, 0, 0]),
                "u": ("基准方向", [0, 0, 1]),
                "q": ("被测轴点 mm", [0.1, 0, 20]),
                "v": ("被测方向", [0.01, 0, 1]),
                "angle": ("倾角限值 °", 0.6),
                "offset": ("偏心限值 mm", 0.2),
            },
            axes,
            "同时给出点线偏心与两直线最小距离",
            "任一方向为零时拒绝",
        ),
        Feature(
            122,
            "孔系相位配对",
            "保持原点不动，枚举同向圆周孔序并最小化转角配准误差",
            {
                "base": ("底座孔心 XY mm", [[12, 0], [0, 20], [-16, 0]]),
                "cover": ("盖板孔心 XY mm", [[0, 12], [-20, 0], [0, -16]]),
                "allowed": ("容许孔心差 mm", 0.05),
            },
            phase,
            "样例回转负 90 度，无孔心差",
            "两组件孔数不等时拒绝",
        ),
        Feature(
            123,
            "多级装配坐标传递",
            "按父级关系合成轴角变换与局部平移，导出世界矩阵",
            {
                "nodes": (
                    "父级、旋转轴、角度与平移 mm",
                    [
                        {
                            "id": "A",
                            "parent": "",
                            "axis": [0, 0, 1],
                            "degrees": 90,
                            "shift": [1, 0, 0],
                        },
                        {
                            "id": "B",
                            "parent": "A",
                            "axis": [1, 0, 0],
                            "degrees": 0,
                            "shift": [4, 0, 0],
                        },
                    ],
                )
            },
            hierarchy,
            "子级原点经父级旋转后落在 [1,4,0]",
            "多个根或循环引用拒绝",
        ),
        Feature(
            124,
            "平移盒体连续相交",
            "不依赖帧采样，按三轴接触时间求交集",
            {
                "amin": ("移动体最小角 mm", [0, 0, 0]),
                "amax": ("移动体最大角 mm", [1, 1, 1]),
                "bmin": ("固定体最小角 mm", [3, 0, 0]),
                "bmax": ("固定体最大角 mm", [4, 1, 1]),
                "move": ("总位移 mm", [10, 0, 0]),
            },
            swept,
            "仅在 0.2 到 0.4 行程内接触或相交",
            "反向包围盒拒绝，擦边不报体积相交",
        ),
        Feature(
            125,
            "孔轴极限配合",
            "核对最小与最大直径差，区分径向间隙与直径间隙",
            {
                "hole": ("孔径上下界 mm，先小后大", [20, 20.03]),
                "shaft": ("轴径上下界 mm，先小后大", [19.96, 19.99]),
            },
            fit,
            "直径差 0.01 至 0.07 mm，半径差减半",
            "下限大于上限时拒绝",
        ),
        Feature(
            126,
            "螺纹轴向覆盖",
            "从夹层厚度、杆长、螺纹段与孔深求名义重叠长度",
            {
                "plates": ("各夹层厚 mm", [3, 7]),
                "length": ("头下长 mm", 24),
                "thread": ("末端螺纹长 mm", 16),
                "depth": ("可用螺纹孔深 mm", 18),
                "pitch": ("螺距 mm", 1.5),
            },
            fastener,
            "样例名义重叠 14 mm，底余量 4 mm",
            "螺纹长度超过杆长时拒绝",
        ),
        Feature(
            127,
            "受限滑台行程",
            "按滑块实际宽度计算初始位置所在的连续可达区",
            {
                "width": ("滑块宽 mm", 20),
                "length": ("导轨长 mm", 500),
                "start": ("初始左端 mm", 80),
                "obstacles": (
                    "禁区起止 mm",
                    [
                        {"id": "A", "low": 20, "high": 50},
                        {"id": "B", "low": 320, "high": 400},
                    ],
                ),
            },
            travel,
            "左端可达 50 至 300 mm，不能穿过禁区",
            "初始位置重叠时拒绝",
        ),
        Feature(
            128,
            "曲柄滑块关键帧",
            "求整周铰点、滑块和连杆角，导出按物理时间排列的 CSV",
            {
                "radius": ("曲柄半径 mm", 40),
                "rod": ("连杆长 mm", 135),
                "frames": ("每周采样间隔数", 48),
                "rpm": ("转速 r/min", 120),
            },
            crank,
            "首尾姿态闭合，逐帧连杆长度不变",
            "连杆过短拒绝",
        ),
        Feature(
            129,
            "多级齿轮传动链",
            "保留齿数分数比和转动方向，逐级推算转速",
            {
                "rpm": ("输入转速 r/min", 1440),
                "stages": (
                    "主动齿、从动齿、啮合方式",
                    [
                        {"driver": 20, "driven": 60, "mesh": "external"},
                        {"driver": 24, "driven": 72, "mesh": "internal"},
                    ],
                ),
            },
            gears,
            "一次外啮合反向，输出 -160 r/min",
            "非整数齿数和未知啮合方式拒绝",
        ),
        Feature(
            130,
            "拆解与复装编排",
            "由前置件依赖和位移编排并行爆炸视图及逆向回放",
            {
                "parts": (
                    "前置件、位移 mm 与帧间隔",
                    [
                        {"id": "盖", "after": [], "vector": [0, 0, 60], "duration": 18},
                        {
                            "id": "轴",
                            "after": ["盖"],
                            "vector": [100, 0, 0],
                            "duration": 24,
                        },
                    ],
                )
            },
            exploded,
            "拆移与复装时间镜像，位移互逆",
            "循环依赖、未知前置件或零位移拒绝",
        ),
    ]
