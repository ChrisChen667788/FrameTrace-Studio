"""Original industrial teaching diagrams. Deterministic SVG primitives without remote assets."""

import itertools
import math

from ..production_lab.post_base import real, require, seq, whole
from ..production_plus.studio_motion import (
    DARK,
    DUR,
    GOLD,
    ICE,
    LINE,
    MID,
    RED,
    SEA,
    box,
    dot,
    duration,
    graphic,
    line,
    move,
    number,
    path,
    text,
)
from .base import Task


def lesson(name, title, sub, diagram, ms, labels, **metrics):
    # Balance the width of the three caption rails regardless of input magnitudes.
    footer = line(54, 570, 1226, 570)
    for i, (key, value, tone) in enumerate(labels):
        x = 70 + 395 * i
        footer += text(x, 610, key, 19, MID, "start") + text(
            x, 658, value, 32, tone, "start"
        )
        if i:
            footer += line(x - 25, 598, x - 25, 660)
    return graphic(name, title, sub, diagram + footer, ms, **metrics)


def pulse(route, ms, color, width=4):
    return (
        f'<path d="{route}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-dasharray="16 21">'
        + move("stroke-dashoffset", [0, -37 * 12], ms)
        + "</path>"
    )


def ring(x, y, r, col, w):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="none" stroke="{col}" stroke-width="{w}"/>'


def rotate(x, y, a, b, ms):
    return f'<animateTransform attributeName="transform" type="rotate" from="{a} {x} {y}" to="{b} {x} {y}" dur="{ms}ms" fill="freeze"/>'


def split(d):
    ms = duration(d)
    feed = real(d["feed"], 0.001, 1e7)
    product = real(d["product"], 0, feed)
    yield_pct = 100 * product / feed
    tail = feed - product
    body = box(126, 283, 92, 120, DARK, r=10) + text(172, 351, "给矿", 23)
    for amount, y, sign, clr, caption in [
        (product, 235, -1, SEA, "精矿"),
        (tail, 455, 1, GOLD, "尾矿"),
    ]:
        k = amount / feed
        center = 343 + sign * (1 - k) * 67
        route = f"M218 {center} H442 C645 {center} 676 {y} 851 {y} H1010"
        if k:
            body += f'<path d="{route}" stroke-width="{134 * k}" stroke="{clr}" stroke-opacity=".26" fill="none"/>'
            body += pulse(route, ms, clr, min(6, 134 * k))
        body += box(1010, y - 44, 130, 88, DARK) + text(1075, y + 8, caption, 23, clr)
    return lesson(
        "split",
        "选矿 · 干矿分配",
        f"精矿产率 {number(yield_pct)} %",
        body,
        ms,
        [
            ("给料干量", f"{number(feed)} t/h", ICE),
            ("精矿干量", f"{number(product)} t/h", SEA),
            ("尾矿干量", f"{number(tail)} t/h", GOLD),
        ],
        yield_pct=yield_pct,
        tail=tail,
    )


def blend(d):
    ms = duration(d)
    dry = real(d["dry"], 0.001, 1e6)
    water = real(d["water"], 0.001, 1e6)
    ratio = dry / (dry + water)
    height = 290 * ratio
    body = (
        box(88, 210, 188, 265, DARK)
        + text(182, 339, "干矿", 27, GOLD)
        + text(182, 380, "固相", 19, MID)
    )
    body += (
        box(1004, 210, 188, 265, DARK)
        + text(1098, 339, "补水", 27, SEA)
        + text(1098, 380, "液相", 19, MID)
    )
    for x, end, color in [(276, 457, GOLD), (1004, 823, SEA)]:
        body += pulse(f"M{x} 320 H{end}", ms, color, 7)
    body += box(479, 178, 322, 322, LINE, r=15) + box(495, 194, 290, 290, DARK)
    body += box(
        495,
        484,
        290,
        0,
        GOLD,
        move("y", [484, 484 - height], ms) + move("height", [0, height], ms),
        0,
    )
    body += box(
        495,
        484,
        290,
        0,
        SEA,
        move("y", [484, 194], ms) + move("height", [0, 290 - height], ms),
        0,
    )
    return lesson(
        "blend",
        "调浆 · 固液组成",
        "按质量比例展示，非体积刻度",
        body,
        ms,
        [
            ("干矿", f"{number(dry)} t", GOLD),
            ("补水", f"{number(water)} t", SEA),
            ("质量浓度", f"{number(100 * ratio)} %", ICE),
        ],
        solids_pct=100 * ratio,
        total_t=dry + water,
    )


def grid():
    return "".join(
        line(150, y, 1130, y, LINE, 1) for y in (185, 265, 345, 425, 505)
    ) + line(150, 185, 150, 505)


def trace(pts, ms, c):
    length = math.fsum(math.dist(a, b) for a, b in itertools.pairwise(pts))
    return (
        f'<path d="{path(pts)}" stroke="{c}" stroke-width="6" stroke-dasharray="{length} {length}" fill="none">'
        + move("stroke-dashoffset", [length, 0], ms)
        + "</path>"
    )


def pump(d):
    ms = duration(d)
    head = real(d["head"], 1, 10000)
    lift = real(d["lift"], 0, head)
    a = real(d["pump"], 0.00001, 100)
    b = real(d["line"], 0.00001, 100)
    require(head > lift, "关断扬程须高于静扬程")
    flow = math.sqrt((head - lift) / (a + b))
    work = lift + b * flow * flow
    limit = flow * 1.2
    top = max(head, lift + b * limit * limit)
    scale = lambda h: 505 - 320 * h / top
    body = grid()
    for initial, k, color in [(head, -a, SEA), (lift, b, GOLD)]:
        pts = []
        for i in range(121):
            q = limit * i / 120
            if k < 0 and initial + k * q * q < 0:
                pts.append([150 + 980 * math.sqrt(-initial / k) / limit, 505])
                break
            pts.append([150 + 980 * i / 120, scale(initial + k * q * q)])
        body += trace(pts, ms, color)
    x = 150 + 980 / 1.2
    body += line(x, scale(work), x, 505, MID) + dot(
        x, scale(work), 10, ICE, move("opacity", [0, 0, 1], ms, keys=[0, 0.8, 1])
    )
    body += text(1120, 543, "流量 Q", 20, MID) + text(135, 164, "扬程 H", 20, MID)
    return lesson(
        "pump",
        "管网 · 泵工作点",
        "理想二次曲线的交点",
        body,
        ms,
        [
            ("泵曲线", f"{number(head)} − {number(a)} Q²", SEA),
            ("管网曲线", f"{number(lift)} + {number(b)} Q²", GOLD),
            ("工作点", f"{number(flow)} m³/h · {number(work)} m", ICE),
        ],
        flow_m3_h=flow,
        head_m=work,
    )


def peak(d):
    ms = duration(d)
    a = [real(v, 0, 1e7) for v in seq(d["a"], 2, 100)]
    b = [real(v, 0, 1e7) for v in seq(d["b"], len(a), len(a))]
    combined = [x + y for x, y in zip(a, b, strict=True)]
    value = max(combined)
    require(value > 0, "全零负荷无峰值可标注")
    index = combined.index(value)
    body = grid()
    spacing = 980 / len(a)
    width = spacing * 0.65
    for i, (left, total) in enumerate(zip(a, combined, strict=True)):
        x = 150 + spacing * (i + 0.5) - width / 2
        h = 315 * left / value
        k = 315 * total / value
        body += box(
            x,
            505,
            width,
            0,
            SEA,
            move("y", [505, 505 - h], ms) + move("height", [0, h], ms),
            1,
        )
        body += box(
            x,
            505,
            width,
            0,
            GOLD,
            move("y", [505, 505 - k], ms) + move("height", [0, k - h], ms),
            1,
        )
    body += text(150 + spacing * (index + 0.5), 164, "峰值", 21, ICE)
    body += text(150, 543, "1", 18, MID) + text(1130, 543, str(len(a)), 18, MID)
    return lesson(
        "peak",
        "负荷 · 同时峰值",
        f"共 {len(a)} 个等长时段，首次峰值在第 {index + 1} 段",
        body,
        ms,
        [
            ("峰时支路 A", f"{number(a[index])} kW", SEA),
            ("峰时支路 B", f"{number(b[index])} kW", GOLD),
            ("同时峰值", f"{number(value)} kW", ICE),
        ],
        peak_kw=value,
        period=index + 1,
        combined=combined,
    )


def ram(d):
    ms = duration(d)
    area = math.pi * real(d["diameter"], 5, 1000) ** 2 / 4
    stroke = real(d["stroke"], 5, 5000)
    pressure = real(d["pressure"], 0.01, 100)
    force = area * pressure / 1e3
    liters = area * stroke / 1e6
    body = box(173, 212, 472, 260, LINE, r=14) + box(193, 232, 432, 220, DARK)
    body += box(193, 232, 0, 220, SEA, move("width", [0, 366], ms), r=1)
    body += box(223, 305, 586, 74, MID, move("x", [223, 589], ms))
    body += box(193, 232, 64, 220, GOLD, move("x", [193, 559], ms), r=2)
    body += (
        box(625, 258, 38, 168, LINE)
        + line(226, 507, 591, 507, MID)
        + dot(226, 507, 6, ICE)
        + dot(591, 507, 6, ICE)
    )
    body += text(409, 542, f"行程 {number(stroke)} mm", 22)
    return lesson(
        "ram",
        "液压 · 无杆腔伸出",
        "理想静力，忽略损失与背压",
        body,
        ms,
        [
            ("无杆腔压强", f"{number(pressure)} MPa", SEA),
            ("行程耗液量", f"{number(liters)} L", ICE),
            ("理论推力", f"{number(force)} kN", GOLD),
        ],
        force_kn=force,
        volume_l=liters,
    )


def heat(d):
    ms = duration(d)
    hot, cold = [real(v, -200, 1200) for v in seq(d["inlet"], 2, 2)]
    require(hot > cold, "热端入口须高于冷端入口")
    cap_h, cap_c = [real(v, 0.01, 1e6) for v in seq(d["capacity"], 2, 2)]
    eff = real(d["efficiency"], 0, 1)
    duty = eff * min(cap_h, cap_c) * (hot - cold)
    out_h, out_c = hot - duty / cap_h, cold + duty / cap_c
    body = box(326, 205, 628, 280, DARK, r=22)
    for y, x0, x1, clr, source, out in [
        (286, 230, 1050, RED, hot, out_h),
        (411, 1050, 230, SEA, cold, out_c),
    ]:
        body += line(x0, y, x1, y, LINE, 42) + pulse(f"M{x0} {y} H{x1}", ms, clr, 12)
        body += text(x0, y - 46, f"{number(source)} °C", 23, clr) + text(
            x1, y - 46, f"{number(out)} °C", 23, clr
        )
    for x in range(390, 940, 63):
        body += (
            line(x, 316, x, 378, LINE)
            + dot(x, 316, 5, GOLD, move("cy", [316, 378], ms))
            if duty > 0
            else line(x, 316, x, 378, LINE)
        )
    return lesson(
        "heat",
        "换热 · 逆向流动",
        "按给定有效度推演能量传递",
        body,
        ms,
        [
            ("热侧出口", f"{number(out_h)} °C", RED),
            ("冷侧出口", f"{number(out_c)} °C", SEA),
            ("热流率", f"{number(duty)} kW", GOLD),
        ],
        duty_kw=duty,
        hot_out=out_h,
        cold_out=out_c,
    )


def gears(d):
    ms = duration(d)
    left, right = [whole(v, 12, 96) for v in seq(d["teeth"], 2, 2)]
    ratio = left / right
    rpm = real(d["rpm"], 1, 10000)
    scale = 170 / max(left, right)
    body = ""
    for x, n, turn, color in [
        (640 - left * scale, left, 360, SEA),
        (640 + right * scale, right, -360 * ratio, GOLD),
    ]:
        r = n * scale
        body += ring(x, 343, r, color, 5) + dot(x, 343, 9, ICE)
        body += "<g>" + rotate(x, 343, 0, turn, ms)
        for i in range(n):
            a = math.tau * i / n
            body += line(
                x + (r - 10) * math.cos(a),
                343 + (r - 10) * math.sin(a),
                x + r * math.cos(a),
                343 + r * math.sin(a),
                color,
                2,
            )
        body += line(x, 343, x, 343 - r, color, 4) + dot(x, 343 - r, 9, ICE) + "</g>"
    return lesson(
        "gears",
        "传动 · 外啮合节圆",
        "以主动轮一周示意，非真实时间",
        body,
        ms,
        [
            ("主动轮", f"{number(rpm)} r/min", SEA),
            ("从动轮", f"{number(-rpm * ratio)} r/min", GOLD),
            ("转速绝对比", f"{left} ∶ {right}", ICE),
        ],
        rpm_out=-rpm * ratio,
        turn_deg=-360 * ratio,
    )


def tank(d):
    ms = duration(d)
    area = real(d["area"], 0.01, 1e6)
    height = real(d["height"], 0.01, 10000)
    start = real(d["start"], 0, height)
    hours = real(d["hours"], 0.001, 10000)
    net = real(d["net"], -1e7, 1e7)
    end = start + hours * net / area
    require(0 <= end <= height, "终态超出罐体范围，需考虑溢流或断流")
    y0, y1 = [501 - 313 * h / height for h in (start, end)]
    body = box(398, 167, 484, 355, LINE, r=16) + box(419, 188, 442, 313, DARK, r=1)
    body += box(
        419,
        y0,
        442,
        501 - y0,
        SEA,
        move("y", [y0, y1], ms) + move("height", [501 - y0, 501 - y1], ms),
        r=0,
    )
    body += line(335, y0, 892, y0, GOLD, 3)
    for i in range(6):
        y = 501 - 313 * i / 5
        body += line(893, y, 922, y, MID) + text(
            942, y + 6, f"{number(height * i / 5)} m", 19, MID, "start"
        )
    body += dot(358, y0, 9, ICE, move("cy", [y0, y1], ms))
    return lesson(
        "level",
        "储罐 · 液位变化",
        f"恒截面 {number(area)} m² · 持续 {number(hours)} h",
        body,
        ms,
        [
            ("初始液位", f"{number(start)} m", GOLD),
            ("净流量", f"{number(net)} m³/h", ICE),
            ("终态液位", f"{number(end)} m", SEA),
        ],
        end_m=end,
        delta_m3=net * hours,
    )


def dial(d):
    ms = duration(d)
    low = real(d["low"])
    high = real(d["high"], low + 1e-5, 1e7)
    action = real(d["action"], low, high)
    value = real(d["value"], low, high)
    frac = (value - low) / (high - low)
    body = ""
    for i in range(51):
        a = math.pi * i / 50
        r = 265 if i % 5 == 0 else 289
        body += line(
            640 - r * math.cos(a),
            480 - r * math.sin(a),
            640 - 305 * math.cos(a),
            480 - 305 * math.sin(a),
            RED if low + (high - low) * i / 50 >= action else SEA,
            6,
        )
    body += text(327, 525, number(low), 21) + text(955, 525, number(high), 21)
    body += (
        "<g>"
        + rotate(640, 480, 0, 180 * frac, ms)
        + line(640, 480, 388, 480, ICE, 8)
        + "</g>"
        + dot(640, 480, 19, GOLD)
    )
    status = value >= action
    return lesson(
        "dial",
        "仪表 · 量程与标记",
        "阈值仅来自输入",
        body,
        ms,
        [
            ("最终示值", number(value), ICE),
            ("标记值", number(action), GOLD),
            (
                "最终读数状态",
                "达到标记" if status else "低于标记",
                RED if status else SEA,
            ),
        ],
        fraction=frac,
        reached=status,
    )


def conveyor(d):
    ms = duration(d)
    speed = real(d["speed"], 0.01, 30)
    distance = real(d["distance"], 0.1, 10000)
    load = real(d["mass"], 0.01, 500)
    elapsed = distance / speed
    body = (
        box(146, 289, 984, 143, DARK, r=71)
        + line(213, 285, 1060, 285, MID, 9)
        + line(213, 436, 1060, 436, MID, 9)
    )
    for x in (213, 1060):
        body += (
            ring(x, 360, 68, MID, 7)
            + "<g>"
            + rotate(x, 360, 0, math.degrees((1060 - 213) / 75), ms)
        )
        for angle in range(0, 360, 60):
            body += line(
                x,
                360,
                x + 60 * math.cos(math.radians(angle)),
                360 + 60 * math.sin(math.radians(angle)),
                LINE,
                7,
            )
        body += "</g>" + dot(x, 360, 9, ICE)
    body += box(151, 213, 124, 68, GOLD, move("x", [151, 998], ms))
    body += text(640, 506, f"示踪距离 {number(distance)} m", 24)
    return lesson(
        "belt",
        "输送 · 物料行程",
        "匀速带载示意，播放时间已缩放",
        body,
        ms,
        [
            ("带速", f"{number(speed)} m/s", SEA),
            ("实际用时", f"{number(elapsed)} s", GOLD),
            ("理论运量", f"{number(3.6 * speed * load)} t/h", ICE),
        ],
        seconds=elapsed,
        tonnes_h=3.6 * speed * load,
    )


def features():
    return [
        Task(
            471,
            "矿浆两产品干量分配",
            "按同一干基计算产率，用支路带宽表示占比",
            {"feed": ("给料干量 t/h", 100), "product": ("精矿干量 t/h", 35), "ms": DUR},
            split,
            "精矿产率 35%，尾矿 65 t/h",
            "精矿超过给矿拒绝",
        ),
        Task(
            472,
            "调浆组成演示",
            "用质量条带同步累积固液两相",
            {"dry": ("干矿 t", 30), "water": ("补水 t", 70), "ms": DUR},
            blend,
            "质量浓度 30%",
            "水量非正拒绝",
        ),
        Task(
            473,
            "泵与管网工作点动图",
            "求二次曲线稳定交点，绘制扬程与流量曲线",
            {
                "head": ("关断扬程 m", 60),
                "lift": ("静扬程 m", 10),
                "pump": ("泵下降系数", 0.003),
                "line": ("管损系数", 0.002),
                "ms": DUR,
            },
            pump,
            "在 100 m³/h 时两侧均为 30 m",
            "静扬程不低于关断扬程拒绝",
        ),
        Task(
            474,
            "支路错峰动效",
            "将同一时段内的两条负荷叠放，标出首次同时峰值",
            {
                "a": ("支路 A 千瓦", [4, 6, 2]),
                "b": ("支路 B 千瓦", [6, 1, 7]),
                "ms": DUR,
            },
            peak,
            "首段 10 kW，非分项峰值和 13 kW",
            "支路长度不一致拒绝",
        ),
        Task(
            475,
            "液压缸行程示意",
            "由无杆腔面积核对理论推力和全行程耗液量",
            {
                "diameter": ("缸径 mm", 100),
                "stroke": ("行程 mm", 300),
                "pressure": ("压强 MPa", 5),
                "ms": DUR,
            },
            ram,
            "推力约 39.27 kN",
            "非正压强拒绝",
        ),
        Task(
            476,
            "逆流换热演示",
            "用热容量流率和有效度推导两端出口温度",
            {
                "inlet": ("热冷入口温度 °C", [90, 20]),
                "capacity": ("热冷容量流率 kW/K", [2, 4]),
                "efficiency": ("有效度", 0.5),
                "ms": DUR,
            },
            heat,
            "热侧出口 55 °C，冷侧出口 37.5 °C",
            "冷热次序错误拒绝",
        ),
        Task(
            477,
            "外啮合传动演示",
            "用节圆半径与齿数关系带动相反旋向的标记",
            {
                "teeth": ("主从轮齿数", [24, 48]),
                "rpm": ("输入转速 r/min", 600),
                "ms": DUR,
            },
            gears,
            "从动轮反转半周",
            "齿数非整数拒绝",
        ),
        Task(
            478,
            "储罐液位推演",
            "按有符号净流量与恒截面积推导终态液位",
            {
                "area": ("罐截面积 m²", 10),
                "start": ("初始液位 m", 2),
                "height": ("罐高 m", 10),
                "net": ("净流量 m³/h", 30),
                "hours": ("累计时长 h", 2),
                "ms": DUR,
            },
            tank,
            "液位从 2 到 8 m",
            "超出罐体拒绝",
        ),
        Task(
            479,
            "线性仪表指针动画",
            "按自定上下限和关注阈值标出读数角度",
            {
                "low": ("下限", 0),
                "high": ("上限", 100),
                "action": ("标记值", 80),
                "value": ("实际示值", 85),
                "ms": DUR,
            },
            dial,
            "终点 153°，达到标记值",
            "示值越界拒绝",
        ),
        Task(
            480,
            "带式输送机示踪",
            "以线载荷和带速同步计算理论运量与行程用时",
            {
                "mass": ("每米载荷 kg", 20),
                "distance": ("示踪距离 m", 45),
                "speed": ("带速 m/s", 3),
                "ms": DUR,
            },
            conveyor,
            "实际 15 s，运量 216 t/h",
            "带速非正拒绝",
        ),
    ]
