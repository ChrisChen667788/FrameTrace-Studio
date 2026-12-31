"""Self-contained data graphics. No script, external font, image or file references."""

import itertools
import math
from xml.sax.saxutils import escape

from ..production_lab.post_base import real, require, schema, seq, whole, word
from .base import Result, Task

ICE = "#F1F8FE"
MID = "#94AFC9"
DARK = "#102844"
LINE = "#315275"
SEA = "#42DED0"
GOLD = "#FFC575"
RED = "#FF8C79"
DUR = ("播放时长 ms", 3000)


def number(v):
    return f"{v:.5g}"


def text(x, y, s, px=24, color=ICE, anchor="middle"):
    return f'<text x="{x}" y="{y}" font-size="{px}" fill="{color}" text-anchor="{anchor}">{escape(str(s))}</text>'


def line(x, y, u, v, color=LINE, weight=2, motion=""):
    return f'<line x1="{x}" y1="{y}" x2="{u}" y2="{v}" stroke="{color}" stroke-width="{weight}">{motion}</line>'


def box(x, y, w, h, fill, anim="", r=5):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}">{anim}</rect>'


def dot(x, y, r, color, anim=""):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{color}">{anim}</circle>'


def move(attr, values, ms, mode="linear", keys=None):
    timing = (
        ' keyTimes="' + ";".join(str(k) for k in keys) + '"' if keys is not None else ""
    )
    return f'<animate attributeName="{attr}" values="{";".join(str(v) for v in values)}" calcMode="{mode}"{timing} dur="{ms}ms" fill="freeze"/>'


def duration(d):
    return whole(d["ms"], 200, 60000, "动效毫秒")


def graphic(name, title, subtitle, body, ms, **data):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720" font-family="sans-serif">'
        + box(0, 0, 1280, 720, "#081C33", r=0)
        + box(54, 45, 7, 37, SEA, r=3)
        + text(82, 76, title, 34, ICE, "start")
        + text(1220, 74, subtitle, 21, MID, "end")
        + line(54, 112, 1226, 112)
        + body
        + "</svg>"
    )
    return Result(
        title + " · " + subtitle,
        dict(ms=ms, **data),
        files={name + ".svg": svg.encode()},
    )


def path(points):
    return "M" + " L".join(f"{x:.5f} {y:.5f}" for x, y in points)


def pipe(d):
    ms = duration(d)
    points = []
    lengths = [0.0]
    for p in seq(d["route"], 2, 80):
        a, b = seq(p, 2, 2)
        pt = [real(a, 90, 1190), real(b, 166, 646)]
        if points:
            dist = math.dist(points[-1], pt)
            require(dist >= 1, "管线相邻点距离不足一像素")
            lengths.append(lengths[-1] + dist)
        points.append(pt)
    s = path(points)
    length = lengths[-1]
    body = f'<g fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="{s}" stroke="{LINE}" stroke-width="34"/>'
    body += (
        f'<path d="{s}" stroke="{SEA}" stroke-width="12" stroke-dasharray="{length} {length}">'
        + move("stroke-dashoffset", [length, 0], ms)
        + "</path></g>"
    )
    body += dot(*points[0], 11, ICE) + dot(*points[-1], 14, GOLD)
    body += f'<circle r="8" fill="{ICE}"><animateMotion path="{s}" dur="{ms}ms" fill="freeze"/></circle>'
    return graphic(
        "pipeline",
        "管线示踪",
        f"路径 {length:.1f} px",
        body,
        ms,
        length=length,
        arrival_ms=[v / length * ms for v in lengths],
    )


def crank(d):
    ms = duration(d)
    radius = real(d["radius"], 0.01, 5000)
    rod = real(d["rod"], 0.01, 50000)
    require(rod > radius, "连杆须长于曲柄半径")
    k = min(180 / radius, 940 / (rod + 2 * radius))
    left = 640 - rod * k / 2
    xs = []
    ys = []
    head = []
    stroke = []
    for i in range(121):
        theta = math.tau * i / 120
        x, y = radius * math.cos(theta), radius * math.sin(theta)
        slide = x + math.sqrt(rod * rod - y * y)
        xs.append(left + k * x)
        ys.append(375 + k * y)
        head.append(left + k * slide)
        stroke.append(slide - (rod - radius))

    def anim(key, v):
        return move(key, v, ms)

    body = (
        line(90, 375, 1190, 375)
        + f'<circle cx="{left}" cy="375" r="{radius * k}" stroke="{LINE}" stroke-width="3" fill="none"/>'
    )
    body += line(left, 375, xs[0], 375, GOLD, 18, anim("x2", xs) + anim("y2", ys))
    body += line(
        xs[0],
        375,
        head[0],
        375,
        SEA,
        13,
        anim("x1", xs) + anim("y1", ys) + anim("x2", head),
    )
    body += dot(left, 375, 10, ICE) + dot(
        xs[0], 375, 10, ICE, anim("cx", xs) + anim("cy", ys)
    )
    body += box(head[0] - 32, 326, 64, 98, MID, anim("x", [v - 32 for v in head]))
    body += text(
        640, 648, f"曲柄 R {number(radius)} mm      连杆 L {number(rod)} mm", 24
    )
    return graphic(
        "slider",
        "曲柄滑块",
        f"行程 {number(2 * radius)} mm",
        body,
        ms,
        step_deg=3,
        displacement_mm=stroke,
    )


def explode(d):
    ms = duration(d)
    parts = schema(d["parts"], "name thickness", 2, 8)
    gap = real(d["gap"], 0.01, 1e5)
    widths = [real(p["thickness"], 0.01, 1e5) for p in parts]
    total = sum(widths)
    span = total + gap * (len(parts) - 1)
    scale = 1050 / span
    require(
        min(widths) * scale >= 5 and gap * scale >= 3, "厚度差或间距过大，请分组绘制"
    )
    pos = 0
    body = line(58, 386, 1222, 386)
    offsets = []
    for i, (p, w) in enumerate(zip(parts, widths)):
        name = word(p["name"], 6)
        x0 = 640 + (pos - total / 2) * scale
        # The centre part of an odd stack is stationary. Do not recover a
        # physical displacement by subtracting two rounded canvas positions.
        shift = gap * (i - (len(parts) - 1) / 2)
        x1 = x0 + shift * scale
        body += box(
            x1,
            280,
            w * scale - 1,
            212,
            [SEA, MID, GOLD][i % 3],
            move("x", [x0, x1], ms),
        )
        x = 100 + 1080 * (i + 0.5) / len(parts)
        y = 174 if i % 2 == 0 else 612
        body += line(
            x,
            y + 10,
            x1 + w * scale / 2,
            276 if i % 2 == 0 else 496,
            MID,
            2,
            move("x2", [x0 + w * scale / 2, x1 + w * scale / 2], ms),
        )
        body += text(x, y, name, 21)
        pos += w
        offsets.append(shift)
    return graphic(
        "spacers",
        "轴向拆分",
        f"合拢 {number(total)} mm   展开 {number(span)} mm",
        body,
        ms,
        length=total,
        span=span,
        offsets_mm=offsets,
    )


def heatmap(d):
    ms = duration(d)
    matrix = seq(d["matrix"], 1, 8)
    n = len(seq(matrix[0], 1, 12))
    values = [[real(v) for v in seq(row, n, n)] for row in matrix]
    low, high = min(map(min, values)), max(map(max, values))
    require(low < high, "热图需要至少两个不同值")
    w, h = 1100 / n, 460 / len(values)
    body = ""
    for i, row in enumerate(values):
        for j, v in enumerate(row):
            t = (v - low) / (high - low)
            color = f"rgb({round(36 + 200 * t)},{round(120 - 38 * t)},{round(174 - 120 * t)})"
            x = 90 + j * w
            y = 161 + i * h
            body += box(
                x,
                y,
                w - 4,
                h - 4,
                color,
                move("opacity", [0] * j + [1] * (n - j), ms)
                if j
                else move("opacity", [0, 1], ms // n),
            )
            body += text(
                x + w / 2 - 2,
                y + h / 2 + 5,
                number(v),
                min(22, int(w / len(number(v)))),
                ICE,
            )
    body += line(
        90,
        145,
        90,
        637,
        GOLD,
        3,
        move("x1", [90, 1190], ms) + move("x2", [90, 1190], ms),
    )
    return graphic(
        "thermal",
        "测点扫描",
        f"最小 {number(low)}   最大 {number(high)}   {word(d['unit'], 8)}",
        body,
        ms,
        low=low,
        high=high,
        hotspots=[
            [i, j]
            for i, row in enumerate(values)
            for j, v in enumerate(row)
            if v == high
        ],
    )


def dimension(d):
    ms = duration(d)
    w, h = (real(v, 0.01, 1e5) for v in seq(d["size"], 2, 2))
    k = min(820 / w, 350 / h)
    require(min(w, h) * k >= 75, "长宽差过大，尺寸线会挤压")
    x = 575 - w * k / 2
    y = 352 - h * k / 2
    u = x + w * k
    v = y + h * k
    body = box(x, y, u - x, v - y, DARK, r=0)
    for xx in [x, u]:
        body += line(xx, y, xx, v + 114, MID)
        body += line(xx - 8, v + 91, xx + 8, v + 75, SEA, 4)
    for yy in [y, v]:
        body += line(x, yy, u + 115, yy, MID)
        body += line(u + 77, yy + 7, u + 91, yy - 7, SEA, 4)
    body += line(x, v + 83, u, v + 83, SEA, 3, move("x2", [x, u], ms))
    body += line(u + 84, y, u + 84, v, SEA, 3, move("y2", [y, v], ms))
    body += text(575, v + 65, number(w), 26) + text(
        u + 105, 360, number(h), 24, ICE, "start"
    )
    return graphic(
        "dimension",
        "矩形外廓标注",
        "尺寸单位 mm",
        body,
        ms,
        px_per_mm=k,
        area_mm2=w * h,
    )


def rose(d):
    ms = duration(d)
    values = [real(v, 0) for v in seq(d["weights"], 4, 36)]
    total = sum(values)
    require(total > 0, "扇区权重不可全零")
    step = math.tau / len(values)
    body = ""
    for r in [80, 160, 230]:
        body += f'<circle cx="640" cy="408" r="{r}" fill="none" stroke="{LINE}" stroke-width="2"/>'
    for i, v in enumerate(values):
        if v == 0:
            continue
        r = 230 * math.sqrt(v / max(values))
        a, b = (i - 0.46) * step, (i + 0.46) * step
        x, y = 640 + r * math.sin(a), 408 - r * math.cos(a)
        u, z = 640 + r * math.sin(b), 408 - r * math.cos(b)
        color = GOLD if v == max(values) else SEA
        body += (
            f'<path fill="{color}" d="M640 408 L{x} {y} A{r} {r} 0 0 1 {u} {z} Z">'
            + move("opacity", [0, 1], ms)
            + "</path>"
        )
    body += (
        text(640, 158, "0°", 20)
        + text(910, 415, "90°", 20)
        + text(640, 672, "180°", 20)
        + text(370, 415, "270°", 20)
    )
    return graphic(
        "rose",
        "方位频数分布",
        f"面积按频数   间隔 {360 / len(values):.2f}°",
        body,
        ms,
        shares=[v / total for v in values],
        peak_deg=[
            i * 360 / len(values) for i, v in enumerate(values) if v == max(values)
        ],
    )


def status(d):
    rows = schema(d["states"], "name ms", 1, 16)
    states = {"停机": MID, "运行": SEA, "告警": RED}
    totals = dict.fromkeys(states, 0)
    colors = []
    starts = []
    ms = 0
    for row in rows:
        name = word(row["name"])
        require(name in states, "只支持停机、运行、告警")
        starts.append(ms)
        colors.append(states[name])
        n = whole(row["ms"], 50, 60000)
        ms += n
        totals[name] += n
    require(ms <= 60000, "播放上限为 60 秒")
    keys = [s / ms for s in starts]
    body = dot(
        640,
        282,
        103,
        colors[-1],
        move("fill", colors, ms, "discrete", keys) if len(rows) > 1 else "",
    )
    for i, color in enumerate(colors):
        body += box(95 + 1090 * keys[i], 449, 1090 * rows[i]["ms"] / ms, 57, color, r=0)
    for i, (key, val) in enumerate(totals.items()):
        x = 276 + 340 * i
        body += dot(x - 108, 604, 10, states[key]) + text(
            x + 10, 612, f"{key}   {val / 1000:g} s"
        )
    body += line(
        1185,
        430,
        1185,
        524,
        ICE,
        4,
        move("x1", [95, 1185], ms) + move("x2", [95, 1185], ms),
    )
    return graphic(
        "states",
        "设备状态回放",
        f"总时长 {ms / 1000:g} s",
        body,
        ms,
        starts_ms=starts,
        totals_ms=totals,
    )


def vibration(d):
    ms = duration(d)
    pts = [tuple(real(v) for v in seq(pair, 2, 2)) for pair in seq(d["xy"], 3, 2000)]
    peak = max(math.hypot(*p) for p in pts)
    require(peak > 0 and len(set(pts)) >= 2, "需要不同的位移测点")
    k = 229 / peak
    projected = [(640 + x * k, 400 - y * k) for x, y in pts]
    length = sum(math.dist(a, b) for a, b in itertools.pairwise(projected))
    require(length >= 0.01, "轨迹小于可绘制精度")
    s = path(projected)
    body = line(373, 400, 907, 400) + line(640, 138, 640, 662)
    body += (
        f'<path d="{s}" stroke="{SEA}" stroke-width="5" fill="none" stroke-dasharray="{length + 1} {length + 1}">'
        + move("stroke-dashoffset", [length + 1, 0], ms)
        + "</path>"
    )
    body += dot(*projected[0], 8, MID) + dot(*projected[-1], 8, GOLD)
    return graphic(
        "orbit",
        "轴心位移轨迹",
        f"最大径向位移 {number(peak)} μm",
        body,
        ms,
        peak_um=peak,
        peak_index=max(range(len(pts)), key=lambda i: math.hypot(*pts[i])),
        path_um=length / k,
    )


def causal(d):
    ms = duration(d)
    rows = schema(d["nodes"], "name parent", 2, 24)
    levels = {}
    indexed = []
    for i, row in enumerate(rows):
        parent = whole(row["parent"], -1, i - 1, "父节点索引")
        require((parent == -1) == (i == 0), "仅首节点是根节点")
        level = 0 if parent < 0 else indexed[parent][0] + 1
        bucket = levels.setdefault(level, [])
        indexed.append([level, len(bucket)])
        bucket.append(i)
    require(
        len(levels) <= 6 and max(map(len, levels.values())) <= 6,
        "最多六层，每层至多六项",
    )
    body = ""
    cards = ""
    coords = []
    for i, (level, pos) in enumerate(indexed):
        x = 140 + 1000 * level / (len(levels) - 1)
        y = 142 + 520 * (pos + 0.5) / len(levels[level])
        coords.append([x, y])
        if i:
            px, py = coords[rows[i]["parent"]]
            body += line(
                px + 80,
                py,
                x - 80,
                y,
                SEA,
                3,
                move("x2", [px + 80, x - 80], ms) + move("y2", [py, y], ms),
            )
        cards += box(x - 80, y - 30, 160, 60, DARK) + text(
            x, y + 7, word(rows[i]["name"], 7), 20
        )
    return graphic(
        "cascade",
        "工序依赖树",
        f"{len(levels)} 层   {len(rows)} 项",
        body + cards,
        ms,
        layout=coords,
        levels=len(levels),
    )


def tolerance(d):
    ms = duration(d)
    origin = real(d["target"])
    tol = real(d["tol"], 0.00001)
    diffs = [(real(v) - origin) / tol for v in seq(d["values"], 2, 32)]
    k = 204 / max(1.15, *map(abs, diffs))
    body = box(86, 400 - k, 1108, 2 * k, DARK) + line(86, 400, 1194, 400, MID)
    for y in [400 - k, 400 + k]:
        body += line(86, y, 1194, y, SEA, 2)
    bad = []
    for i, v in enumerate(diffs):
        x = 86 + 1108 * (i + 0.5) / len(diffs)
        warn = abs(v) > 1 and not math.isclose(abs(v), 1, rel_tol=1e-12)
        if warn:
            bad.append(i + 1)
        body += line(
            x,
            400,
            x,
            400 - k * v,
            RED if warn else GOLD,
            12,
            move("y2", [400, 400 - k * v], ms),
        )
        body += text(x, 665, i + 1, 18)
    return graphic(
        "tolerance",
        "样件偏差",
        f"目标 {number(origin)} ± {number(tol)}   超差 {len(bad)} 件",
        body,
        ms,
        ratios=diffs,
        outliers=bad,
    )


def features():
    return [
        Task(
            321,
            "管线示踪动效",
            "按路径弧长等速揭示流向，计算各拐点抵达时刻",
            {
                "route": (
                    "依次输入管线顶点 xy 像素",
                    [[145, 210], [520, 210], [520, 520], [1120, 520]],
                ),
                "ms": DUR,
            },
            pipe,
            "末端抵达时刻等于总时长",
            "拒绝重合管段",
        ),
        Task(
            322,
            "曲柄滑块演示",
            "按真实杆长约束绘制一周运动，附每 3° 的滑块位移",
            {"radius": ("曲柄半径 mm", 60), "rod": ("连杆长度 mm", 240), "ms": DUR},
            crank,
            "往复行程 120 mm",
            "连杆不足拒绝",
        ),
        Task(
            323,
            "轴向拆分动效",
            "按厚度比例将垫片从合拢状态向外分离，标出各自位移",
            {
                "parts": (
                    "按轴向排序，厚度 mm",
                    [
                        {"name": "止动环", "thickness": 10},
                        {"name": "衬套", "thickness": 44},
                        {"name": "垫片", "thickness": 6},
                    ],
                ),
                "gap": ("展开间隔 mm", 25),
                "ms": DUR,
            },
            explode,
            "总长从 60 变为 110 mm",
            "厚度为零或图上尺寸过小拒绝",
        ),
        Task(
            324,
            "网格测点扫描",
            "二维实测值按列显现，保留并列极大值坐标",
            {
                "matrix": (
                    "矩形测点数组",
                    [[21, 23, 30, 28], [23, 28, 45, 30], [24, 28, 32, 26]],
                ),
                "unit": ("单位", "°C"),
                "ms": DUR,
            },
            heatmap,
            "最高值 45 位于零基第二行第三列",
            "拒绝参差矩阵",
        ),
        Task(
            325,
            "轮廓尺寸动标",
            "按宽高比绘制矩形，动态展开工程尺寸线",
            {"size": ("外廓宽高 mm", [850, 400]), "ms": DUR},
            dimension,
            "两轴像素比例一致",
            "拒绝尺寸线挤压",
        ),
        Task(
            326,
            "方位频数玫瑰图",
            "从正上方顺时针按等角分组，以扇形面积表示频数",
            {"weights": ("各方向非负频数", [2, 5, 9, 4, 1, 2, 4, 3]), "ms": DUR},
            rose,
            "最大扇区指向 90°",
            "拒绝全零",
        ),
        Task(
            327,
            "设备状态回放",
            "将运行、告警与停机记录转成按时切换的信号灯及时间条",
            {
                "states": (
                    "状态名及持续毫秒",
                    [
                        {"name": "运行", "ms": 2100},
                        {"name": "告警", "ms": 800},
                        {"name": "停机", "ms": 1100},
                    ],
                )
            },
            status,
            "总长 4 秒，告警占 0.8 秒",
            "拒绝未知状态",
        ),
        Task(
            328,
            "轴心轨迹描线",
            "等比例绘制同步横纵位移轨迹，定位径向峰值",
            {
                "xy": (
                    "位移序列，单位 μm",
                    [[5, 0], [18, 10], [0, 26], [-20, 12], [-10, -12], [5, 0]],
                ),
                "ms": DUR,
            },
            vibration,
            "最大半径 26 μm",
            "拒绝静止序列",
        ),
        Task(
            329,
            "工序依赖树展开",
            "按上游关系逐层排位，画出从父节点延伸的连接线",
            {
                "nodes": (
                    "父节点用零基编号，首项填 -1",
                    [
                        {"name": n, "parent": p}
                        for n, p in [
                            ("进料", -1),
                            ("粗筛", 0),
                            ("细筛", 0),
                            ("回收", 1),
                            ("收集", 2),
                        ]
                    ],
                ),
                "ms": DUR,
            },
            causal,
            "首节点分两支，合计三层",
            "拒绝前向引用和第二个根",
        ),
        Task(
            330,
            "逐件偏差带",
            "围绕目标线展开正负偏差，按对称公差标出越界件号",
            {
                "target": ("目标值", 20),
                "tol": ("单侧允许偏差", 0.1),
                "values": ("按件号的测量值", [20.03, 19.9, 20.12, 20.08, 19.98]),
                "ms": DUR,
            },
            tolerance,
            "第 3 件越界，第 2 件恰在边界",
            "拒绝非正公差",
        ),
    ]
