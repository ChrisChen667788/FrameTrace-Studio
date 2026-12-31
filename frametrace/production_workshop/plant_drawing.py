"""Dimensioned reference points and SVG/DXF drawings, model space in millimetres."""

import math
from itertools import pairwise

from ..production_lab.industry_common import array, check, integer, number, positive
from ..production_lab.industry_parts import mm, span
from ..production_plus.studio_motion import GOLD, MID, SEA, line
from .base import Task
from .plant_common import sheet


class Drawing:
    def __init__(self):
        self.items = []

    def poly(self, points, layer="EDGE"):
        for p, q in pairwise(points):
            if p != q:
                self.items.append(("LINE", layer, *p, *q))

    def circle(self, x, y, r, layer="EDGE"):
        self.items.append(("CIRCLE", layer, x, y, r))

    def done(self):
        xs = []
        ys = []
        for kind, _, x, y, *rest in self.items:
            if kind == "LINE":
                xs.extend([x, rest[0]])
                ys.extend([y, rest[1]])
            else:
                r = rest[0]
                xs.extend([x - r, x + r])
                ys.extend([y - r, y + r])
        scale = min(1100 / (max(xs) - min(xs) or 1), 460 / (max(ys) - min(ys) or 1))
        cx = (max(xs) + min(xs)) / 2
        cy = (max(ys) + min(ys)) / 2
        body = ""
        rows = [
            "0",
            "SECTION",
            "2",
            "HEADER",
            "9",
            "$ACADVER",
            "1",
            "AC1015",
            "9",
            "$INSUNITS",
            "70",
            "4",
            "0",
            "ENDSEC",
            "0",
            "SECTION",
            "2",
            "ENTITIES",
        ]
        for kind, layer, x, y, *rest in self.items:
            color = {"EDGE": SEA, "REF": MID, "MARK": GOLD}[layer]
            u = 640 + scale * (x - cx)
            v = 380 - scale * (y - cy)
            rows += [
                "0",
                kind,
                "100",
                "AcDbEntity",
                "8",
                layer,
                "100",
                "AcDbLine" if kind == "LINE" else "AcDbCircle",
                "10",
                str(x),
                "20",
                str(y),
                "30",
                "0",
            ]
            if kind == "LINE":
                a, b = rest
                body += line(
                    u, v, 640 + scale * (a - cx), 380 - scale * (b - cy), color, 3
                )
                rows += ["11", str(a), "21", str(b), "31", "0"]
            else:
                r = rest[0]
                body += f'<circle cx="{u}" cy="{v}" r="{scale * r}" fill="none" stroke="{color}" stroke-width="3"/>'
                rows += ["40", str(r)]
        rows += ["0", "ENDSEC", "0", "EOF", ""]
        return body, "\r\n".join(rows).encode("ascii")


def oval(d):
    a = [positive(v) for v in array(d["inlet"], "入口", 2)]
    b = [positive(v) for v in array(d["outlet"], "出口", len(a), len(a))]
    left = round(max(a) - min(a), 12)
    right = round(max(b) - min(b), 12)
    values = [[i + 1, x, y, y - x] for i, (x, y) in enumerate(zip(a, b, strict=True))]
    return sheet(
        "diameters",
        "两端孔径极差",
        f"入口径差 {left:g} mm，出口径差 {right:g} mm",
        {
            "inlet_mm": left,
            "outlet_mm": right,
            "mean_shift_mm": math.fsum(b) / len(b) - math.fsum(a) / len(a),
            "readings": values,
        },
        "方向按序一一对应。有限直径极差不等同于最小区域法圆度。",
        ["方向", "入口 mm", "出口 mm", "差 mm"],
        values,
        bars=("mm", [("入口", left), ("出口", right)]),
    )


def rack(d):
    width, side, diag = span(d, "width", "side", "diagonal")
    check(abs(width - side) < diag < width + side, "对角线与两边不能成三角形")
    shift = (diag**2 - width**2 - side**2) / (2 * width)
    check(abs(shift) < side, "平面已退化")
    height = math.sqrt(side**2 - shift**2)
    pts = [(0, 0), (width, 0), (width + shift, height), (shift, height)]
    g = Drawing()
    g.poly([*pts, pts[0]])
    g.poly([pts[0], pts[2]], "MARK")
    g.poly([pts[1], pts[3]], "REF")
    other = math.dist(pts[1], pts[3])
    return sheet(
        "frame",
        "平行框斜偏",
        f"上边水平偏移 {shift:.6g} mm",
        {"shift_mm": shift, "other_mm": other, "corners": pts},
        "假设两对边分别平行。输入左下至右上的对角线。",
        ["X mm", "Y mm"],
        pts,
        shape=g.done(),
    )


def belt(d):
    a, b, c = span(d, "left", "right", "centers")
    r, s = a / 2, b / 2
    check(c > r + s, "轮缘相交或相切")
    k = (r - s) / c
    h = math.sqrt(1 - k * k)
    angle = math.asin(k)
    length = 2 * c * h + r * (math.pi + 2 * angle) + s * (math.pi - 2 * angle)
    g = Drawing()
    g.circle(0, 0, r, "REF")
    g.circle(c, 0, s, "REF")
    table = []
    for direction in [1, -1]:
        p = (k * r, direction * h * r)
        q = (c + k * s, direction * h * s)
        g.poly([p, q])
        table.append([*p, *q])
    return sheet(
        "belt",
        "开口带外公切线",
        f"理论节线总长 {length:.6g} mm",
        {
            "length_mm": length,
            "left_wrap_deg": 180 + math.degrees(2 * angle),
            "tangents": table,
        },
        "采用节圆直径，两直段加两包角弧长。忽略弹性伸长。",
        ["起点X", "起点Y", "止点X", "止点Y"],
        table,
        shape=g.done(),
    )


def arm(d):
    r = mm(d["arm"])
    x, y = [number(n) for n in array(d["base"], "缸底", 2, 2)]
    check(math.hypot(x, y) > 0.1, "缸底不得与转轴重合")
    a, b = [number(z, "角度", -360, 360) for z in array(d["range"], "转角", 2, 2)]
    check(a < b and b - a <= 360, "转角区间无效")
    base = math.degrees(math.atan2(y, x))
    angles = [a, *[base + 180 * k for k in range(-3, 4) if a < base + 180 * k < b], b]
    g = Drawing()
    table = []
    for t in angles:
        p = (r * math.cos(math.radians(t)), r * math.sin(math.radians(t)))
        length = math.dist(p, (x, y))
        check(length > 0.001, "驱动杆长度退化")
        table.append([t, *p, length])
        g.poly([(0, 0), p])
        g.poly([(x, y), p], "MARK")
    lengths = [v[-1] for v in table]
    travel = max(lengths) - min(lengths)
    return sheet(
        "rocker",
        "摆臂缸销距极值",
        f"最大销距差 {travel:.6g} mm",
        {"extrema": table, "travel_mm": travel},
        "列区间端点及共线姿态。仅作几何核对，不判断机构能否穿过死点。",
        ["角度 °", "X", "Y", "销距 mm"],
        table,
        shape=g.done(),
    )


def arc(d):
    chord, sag = span(d, "chord", "rise")
    check(sag <= chord / 2, "只支持小于等于半圆的弓高")
    r = (chord * chord / 4 + sag * sag) / (2 * sag)
    half = 2 * math.atan(2 * sag / chord)
    count = integer(d["segments"], "分段", 2, 128)
    points = []
    for j in range(count + 1):
        t = half * (2 * j / count - 1)
        points.append((r * math.sin(t), sag - 2 * r * math.sin(t / 2) ** 2))
    g = Drawing()
    g.poly(points)
    g.poly([points[0], points[-1]], "REF")
    return sheet(
        "arch",
        "弦高反求圆弧样板",
        f"半径 {r:.6g} mm",
        {
            "radius_mm": r,
            "length_mm": 2 * r * half,
            "max_error_mm": r * 2 * math.sin(half / count / 2) ** 2,
        },
        "DXF 为等角折线，最大弦偏差单列。",
        ["X mm", "Y mm"],
        points,
        shape=g.done(),
    )


def cylinder_cut(d, tee):
    diameter = mm(d["diameter"])
    r = diameter / 2
    n = integer(d["samples"], "分段", 8, 240)
    check(n % 4 == 0, "分段须为四的倍数")
    if tee:
        main = mm(d["main"]) / 2
        check(main > r, "主管须比支管大")
        title = "正交支管相贯口"
        height = main - math.sqrt(main**2 - r**2)
    else:
        tilt = math.tan(math.radians(number(d["angle"], "切面倾角", 0.1, 85)))
        title = "斜截管展开线"
        height = diameter * tilt
    table = []
    for j in range(n + 1):
        t = math.tau * j / n
        y = (
            main - math.sqrt(main * main - (r * math.sin(t)) ** 2)
            if tee
            else r * (1 + math.cos(t)) * tilt
        )
        table.append([360 * j / n, r * t, y])
    g = Drawing()
    g.poly([(x, y) for _, x, y in table])
    g.poly([(0, 0), (math.tau * r, 0)], "REF")
    return sheet(
        "saddle" if tee else "mitre",
        title,
        f"展开高差 {height:.6g} mm",
        {"developed_mm": math.tau * r, "height_mm": height, "path": table},
        "以外表面放样，纵坐标从最低展开线量起，不含壁厚补偿与焊缝余量。",
        ["方位 °", "展开 mm", "纵坐标 mm"],
        table,
        shape=g.done(),
    )


def saddle(d):
    return cylinder_cut(d, True)


def mitre(d):
    return cylinder_cut(d, False)


def pitch(d):
    w, h, dx, dy, b = span(d, "width", "height", "x", "y", "hole")
    a = integer(d["cols"], "列", 2, 15)
    c = integer(d["rows"], "行", 2, 15)
    check(
        min(dx, dy) > b and (a - 1) * dx + b < w and (c - 1) * dy + b < h,
        "孔系越界或孔相交",
    )
    g = Drawing()
    g.poly([(0, 0), (w, 0), (w, h), (0, h), (0, 0)], "REF")
    pts = []
    for i in range(c):
        for j in range(a):
            s = j if i % 2 == 0 else a - 1 - j
            x = (w + (2 * s - a + 1) * dx) / 2
            y = (h + (2 * i - c + 1) * dy) / 2
            pts.append([len(pts) + 1, x, y])
            g.circle(x, y, b / 2)
    g.poly([(x, y) for _, x, y in pts], "MARK")
    return sheet(
        "layout",
        "矩阵孔蛇形点序",
        f"共 {len(pts)} 个定位点",
        {"points": pts, "travel_mm": c * (a - 1) * dx + (c - 1) * dy},
        "折线仅标示量测顺序，不输出机床代码。",
        ["次序", "X mm", "Y mm"],
        pts,
        shape=g.done(),
    )


def polygon(d):
    n = integer(d["sides"], "边数", 3, 48)
    side = mm(d["flat"])
    apothem = side / 2
    radius = apothem / math.cos(math.pi / n)
    bore = mm(d["bore"])
    check(bore < side, "孔径达到内切直径")
    pts = [
        (radius * math.cos(math.tau * i / n), radius * math.sin(math.tau * i / n))
        for i in range(n)
    ]
    area = n * apothem**2 * math.tan(math.pi / n) - math.pi * bore**2 / 4
    g = Drawing()
    g.poly([*pts, pts[0]])
    g.circle(0, 0, bore / 2)
    return sheet(
        "polygon",
        "等边端盖定位图",
        f"扣孔净面积 {area:.6g} mm²",
        {"area_mm2": area, "corner_radius_mm": radius, "vertices": pts},
        "以内切圆直径定尺寸，首顶点沿正 X。",
        ["顶点X", "顶点Y"],
        pts,
        shape=g.done(),
    )


def align(d):
    readings = []
    g = Drawing()
    for pt in array(d["points"], "孔测点", 1, 100):
        x, y, u, v = [number(n) for n in array(pt, "名义与实测", 4, 4)]
        delta = math.hypot(x - u, y - v)
        readings.append([x, y, u, v, delta])
    tol = positive(d["limit"])
    amp = positive(d["scale"], high=1000)
    for x, y, u, v, delta in readings:
        g.circle(x, y, tol * amp, "REF")
        g.poly(
            [(x, y), (x + (u - x) * amp, y + (v - y) * amp)],
            "MARK" if delta > tol + 1e-10 else "EDGE",
        )
    failed = [i + 1 for i, row in enumerate(readings) if row[-1] > tol + 1e-10]
    return sheet(
        "vectors",
        "孔心偏差矢量图",
        f"{len(failed)} 处超出输入半径",
        {"failed": failed, "offsets": readings},
        "偏移与半径圈按同倍率放大，CSV 保留实测毫米值。示意图不能作为加工图。",
        ["名义X", "名义Y", "实测X", "实测Y", "径向偏差"],
        readings,
        shape=g.done(),
    )


def features():
    return [
        Task(
            411,
            "两端孔径极差",
            "比较同向测径组的入口、出口极差与平均径差",
            {
                "inlet": ("入口各向直径 mm", [40, 40.22, 40.12]),
                "outlet": ("出口各向直径 mm", [40.01, 40.15, 40.10]),
            },
            oval,
            "入口 0.22 mm、出口 0.14 mm",
            "两端测点数量不同拒绝",
        ),
        Task(
            412,
            "平行框对角反算",
            "以两邻边和一条对角线恢复上边水平偏移",
            {
                "width": ("底边 mm", 300),
                "side": ("斜边 mm", 100),
                "diagonal": ("左下至右上 mm", 340),
            },
            rack,
            "上边向右偏 26 mm",
            "退化三角形拒绝",
        ),
        Task(
            413,
            "带轮外公切线展开",
            "求开口带上下切点与实际包角，不用近似带长式",
            {
                "left": ("左节径 mm", 160),
                "right": ("右节径 mm", 80),
                "centers": ("中心距 mm", 200),
            },
            belt,
            "较大轮包角超过 180°",
            "节圆相触拒绝",
        ),
        Task(
            414,
            "摆臂驱动销距极值",
            "扫描指定角区间的端点及所有共线角",
            {
                "arm": ("臂长 mm", 80),
                "base": ("缸底 XY mm", [160, 0]),
                "range": ("起止角 °", [-60, 60]),
            },
            arm,
            "区间中间的 0° 为最短销距",
            "零长度销距拒绝",
        ),
        Task(
            415,
            "弦高圆弧样板",
            "从跨度和弓高反求半径，输出采样点与最大弦偏差",
            {
                "chord": ("弦长 mm", 120),
                "rise": ("弓高 mm", 20),
                "segments": ("分段数", 16),
            },
            arc,
            "半径 100 mm",
            "超过半圆范围拒绝",
        ),
        Task(
            416,
            "正交支管相贯口放样",
            "展开中心相交的两圆管外表面交线",
            {
                "diameter": ("支管外径 mm", 60),
                "main": ("主管外径 mm", 100),
                "samples": ("等角分段数", 48),
            },
            saddle,
            "展开高差 10 mm",
            "主管不大于支管拒绝",
        ),
        Task(
            417,
            "斜截管切口展开",
            "以垂直轴线平面为零倾角，计算斜截面展开折线",
            {
                "diameter": ("外径 mm", 80),
                "angle": ("倾角 °", 45),
                "samples": ("等角分段数", 48),
            },
            mitre,
            "最大展开高差 80 mm",
            "过大倾角拒绝",
        ),
        Task(
            418,
            "矩阵孔蛇形定位图",
            "从左下至右上按行交替方向，给出巡检点位和行程",
            {
                "width": ("板宽 mm", 120),
                "height": ("板高 mm", 80),
                "x": ("列距 mm", 30),
                "y": ("行距 mm", 24),
                "hole": ("孔径 mm", 10),
                "cols": ("列数", 4),
                "rows": ("行数", 3),
            },
            pitch,
            "12 个点合计 318 mm",
            "孔触及边界拒绝",
        ),
        Task(
            419,
            "正多边端盖定位图",
            "内切圆控制外轮廓，输出角点和扣孔面积",
            {
                "sides": ("边数", 6),
                "flat": ("内切直径 mm", 60),
                "bore": ("中心孔径 mm", 24),
            },
            polygon,
            "六顶点在同一外接圆",
            "内孔触及平边拒绝",
        ),
        Task(
            420,
            "孔心偏差放大复核",
            "按相同倍率叠加各孔的偏差矢量及允许半径圈",
            {
                "points": (
                    "逐孔 名义XY、实测XY mm",
                    [[0, 0, 0.06, 0.08], [50, 0, 50.12, 0], [25, 30, 25, 30.03]],
                ),
                "limit": ("径向上限 mm", 0.1),
                "scale": ("示意倍率", 85),
            },
            align,
            "第 2 项超限，边界点不计超限",
            "倍率为零拒绝",
        ),
    ]
