"""Ten editable nominal solids. Only planar surfaces and vertical cylinders."""

from math import cos, hypot, pi, sin, tau

from ..production_lab.industry_common import array, check, integer, number
from ..production_lab.industry_parts import box, cut, cylinder, mm, span
from ..production_plus.plant_parts import prism, solid
from ..studio_ops.v204 import boolean
from .base import Task


def blank(diameter, height, z=0):
    return cylinder(0, 0, z, diameter / 2, height)


def drill(shape, diameter, height, x=0, y=0):
    return cut(shape, cylinder(x, y, -1, diameter / 2, height + 2))


def fuse(a, b):
    return boolean(a, b, "fuse")


def disk(d):
    return pi * d * d / 4


def ring(x, y, n, pcd):
    for i in range(n):
        yield x + pcd * cos(tau * i / n) / 2, y + pcd * sin(tau * i / n) / 2


def nozzle(d):
    flange, t, h, neck, bore, pcd, hole = span(
        d, "flange", "plate", "height", "neck", "bore", "pcd", "hole"
    )
    n = integer(d["count"], "孔数", 3, 20)
    check(bore + 0.2 <= neck and h >= t + 0.1, "轴孔穿壁或接管过短")
    check(
        neck + 0.2 <= pcd - hole
        and pcd + hole + 0.2 <= flange
        and pcd * sin(pi / n) >= hole + 0.1,
        "孔系碰管壁、外沿或相邻孔",
    )

    def build():
        a = fuse(blank(flange, t), blank(neck, h - t, t))
        a = drill(a, bore, h)
        for x, y in ring(0, 0, n, pcd):
            a = drill(a, hole, t, x, y)
        return a

    volume = (disk(flange) - n * disk(hole)) * t + disk(neck) * (h - t) - disk(bore) * h
    return solid(d, "法兰接管", build, [flange, flange, h], volume)


def gauge(d):
    outer, inside, h, lip, web, port = span(
        d, "outer", "inside", "height", "lip", "bottom", "port"
    )
    check(
        port + 0.2 <= inside
        and inside + 0.2 <= outer
        and web + 0.1 <= h
        and port + 0.2 <= lip <= inside,
        "底孔、入口、表腔或底厚不成立",
    )
    check(lip + 0.2 <= inside, "表肩需要径向余量")
    depth = mm(d["seat"])
    check(depth + 0.1 <= h - web, "台阶超过表腔")

    def build():
        a = drill(blank(outer, h), port, h)
        b = cut(a, blank(lip, h + 1, web))
        return cut(b, blank(inside, depth + 1, h - depth))

    volume = (
        disk(outer) * h
        - disk(port) * web
        - disk(lip) * (h - web - depth)
        - disk(inside) * depth
    )
    return solid(d, "表头安装杯", build, [outer, outer, h], volume)


def spool(d):
    rim, shaft, bore, t, g = span(d, "rim", "core", "bore", "flank", "gap")
    check(bore + 0.2 <= shaft <= rim - 0.2, "筒芯壁厚或轮缘高度不足")
    h = 2 * t + g

    def build():
        body = fuse(fuse(blank(rim, t), blank(shaft, g, t)), blank(rim, t, t + g))
        return drill(body, bore, h)

    return solid(
        d,
        "收缆筒",
        build,
        [rim, rim, h],
        2 * disk(rim) * t + disk(shaft) * g - disk(bore) * h,
    )


def tube_sheet(d):
    w, h, t, xp, yp, b = span(
        d, "width", "height", "plate", "pitch", "row_pitch", "bore"
    )
    cols = integer(d["columns"], "每排孔数", 2, 8)
    rows = integer(d["rows"], "排数", 2, 8)
    check(rows * cols <= 32, "最多 32 孔")
    check(
        min(xp, hypot(xp / 2, yp), 2 * yp if rows > 2 else xp) >= b + 0.1,
        "相邻排或隔排穿孔",
    )
    mx = (w - (cols - 0.5) * xp) / 2
    my = (h - (rows - 1) * yp) / 2
    check(min(mx, my) >= b / 2 + 0.1, "孔系越过管板边缘")

    def build():
        a = box(0, 0, 0, w, h, t)
        for i in range(rows):
            for j in range(cols):
                a = drill(a, b, t, mx + (j + 0.5 * (i % 2)) * xp, my + i * yp)
        return a

    return solid(d, "换热管板", build, [w, h, t], (w * h - cols * rows * disk(b)) * t)


def track(d):
    width, h, depth, a, g = span(d, "width", "height", "length", "wall", "opening")
    check(2 * a + 0.1 <= h and g + 2 * a + 0.2 <= width, "导轨壁厚或唇边不足")
    x = (width - g) / 2
    y = width - x
    pts = [
        (0, 0),
        (width, 0),
        (width, h),
        (y, h),
        (y, h - a),
        (width - a, h - a),
        (width - a, a),
        (a, a),
        (a, h - a),
        (x, h - a),
        (x, h),
        (0, h),
    ]
    return solid(
        d,
        "开口槽轨",
        lambda: prism(pts, depth),
        [width, h, depth],
        (width * h - (width - 2 * a) * (h - 2 * a) - g * a) * depth,
    )


def index_wheel(d):
    outer, bore, t, hole, pitch = span(d, "diameter", "bore", "plate", "hole", "pcd")
    n = integer(d["divisions"], "等分数", 4, 32)
    missing = integer(d["skip"], "基准缺位数", 1, n - 2)
    check(
        bore + 0.2 <= pitch - hole
        and pitch + hole + 0.2 <= outer
        and pitch * sin(pi / n) >= hole + 0.1,
        "码孔边距不足",
    )

    def build():
        part = drill(blank(outer, t), bore, t)
        for x, y in list(ring(0, 0, n, pitch))[missing:]:
            part = drill(part, hole, t, x, y)
        return part

    return solid(
        d,
        "光电码盘",
        build,
        [outer, outer, t],
        (disk(outer) - disk(bore) - (n - missing) * disk(hole)) * t,
    )


def island(d):
    w, h, t, boss, e, b = span(d, "width", "height", "plate", "boss", "rise", "bore")
    x, y = [number(i) for i in array(d["center"], "凸台中心", 2, 2)]
    check(
        b + 0.2 <= boss and min(x, y, w - x, h - y) >= boss / 2 + 0.1,
        "凸台或孔超出底面",
    )

    def build():
        a = fuse(box(0, 0, 0, w, h, t), cylinder(x, y, t, boss / 2, e))
        return drill(a, b, t + e, x, y)

    return solid(
        d,
        "传感器安装座",
        build,
        [w, h, t + e],
        w * h * t + disk(boss) * e - disk(b) * (t + e),
    )


def grille(d):
    w, h, t, l, b, p = span(d, "width", "height", "plate", "slot", "gap", "pitch")
    n = integer(d["count"], "缝数", 2, 30)
    check(
        l + 0.2 <= w and p >= b + 0.1 and (n - 1) * p + b + 0.2 <= h,
        "条缝重叠或边框不足",
    )

    def build():
        a = box(0, 0, 0, w, h, t)
        for i in range(n):
            y = (h - b - (n - 1) * p) / 2 + i * p
            a = cut(a, box((w - l) / 2, y, -1, l, b, t + 2))
        return a

    return solid(d, "平缝筛板", build, [w, h, t], (w * h - n * b * l) * t)


def fork(d):
    w, h, t, g, depth, b, margin = span(
        d, "width", "length", "thickness", "gap", "depth", "pin", "edge"
    )
    wall = (w - g) / 2
    check(
        wall >= b + 0.2
        and b / 2 + 0.1 <= margin <= depth - b / 2 - 0.1
        and depth + 0.1 <= h,
        "叉臂或销孔净距不足",
    )

    def build():
        a = cut(box(0, 0, 0, w, h, t), box(wall, h - depth, -1, g, depth + 1, t + 2))
        for x in [wall / 2, w - wall / 2]:
            a = drill(a, b, t, x, h - margin)
        return a

    return solid(
        d, "双耳连接片", build, [w, h, t], (w * h - g * depth - 2 * disk(b)) * t
    )


def hollow(d):
    w, h, l = span(d, "width", "height", "length")
    a, b, c, e = [mm(v) for v in array(d["walls"], "壁厚", 4, 4)]
    check(a + b + 0.1 <= w and c + e + 0.1 <= h, "空腔消失")

    def build():
        return cut(box(0, 0, 0, w, h, l), box(a, c, -1, w - a - b, h - c - e, l + 2))

    return solid(
        d, "偏壁矩管", build, [w, h, l], (w * h - (w - a - b) * (h - c - e)) * l
    )


def features():
    return [
        Task(
            401,
            "法兰接管实体",
            "接管、法兰和安装孔一体成型，检查管壁与分度孔净距",
            {
                "flange": ("法兰外径 mm", 120),
                "plate": ("盘厚 mm", 12),
                "height": ("总高 mm", 80),
                "neck": ("管外径 mm", 60),
                "bore": ("管内径 mm", 48),
                "pcd": ("分度圆直径 mm", 92),
                "count": ("孔数", 6),
                "hole": ("安装孔径 mm", 10),
            },
            nozzle,
            "总高含盘厚，安装孔只穿法兰",
            "分度孔碰管壁拒绝",
        ),
        Task(
            402,
            "仪表台阶安装杯",
            "按表圈、表腔和底部进线口生成二级承台",
            {
                "outer": ("外径 mm", 86),
                "inside": ("表圈座径 mm", 80),
                "height": ("杯深含底 mm", 38),
                "lip": ("表腔直径 mm", 72),
                "bottom": ("底厚 mm", 5),
                "port": ("进线孔径 mm", 16),
                "seat": ("表圈座深 mm", 6),
            },
            gauge,
            "每段体积只扣当段孔径",
            "表圈座深触底拒绝",
        ),
        Task(
            403,
            "双挡边收缆筒",
            "连接芯管与两个挡边并打通中心孔",
            {
                "rim": ("挡边外径 mm", 100),
                "core": ("筒芯直径 mm", 50),
                "bore": ("通孔径 mm", 25),
                "flank": ("单侧挡边厚 mm", 4),
                "gap": ("绕线净宽 mm", 68),
            },
            spool,
            "总宽 76 mm，通孔贯穿三段",
            "芯管无壁厚拒绝",
        ),
        Task(
            404,
            "换热器错排管板",
            "按整排和半节距交替钻孔，同查隔排间距",
            {
                "width": ("板宽 mm", 120),
                "height": ("板高 mm", 100),
                "plate": ("厚 mm", 8),
                "pitch": ("横向节距 mm", 28),
                "row_pitch": ("行距 mm", 22),
                "bore": ("孔径 mm", 15),
                "columns": ("每排孔数", 3),
                "rows": ("排数", 4),
            },
            tube_sheet,
            "12 孔，奇偶排偏移 14 mm",
            "隔排撞孔或越界拒绝",
        ),
        Task(
            405,
            "内折唇开口槽轨",
            "沿长度挤出带对称内唇的 C 形导向截面",
            {
                "width": ("外宽 mm", 50),
                "height": ("外高 mm", 32),
                "length": ("长度 mm", 150),
                "wall": ("等壁厚 mm", 3),
                "opening": ("开口净宽 mm", 26),
            },
            track,
            "内腔扣去开口，双唇各 9 mm",
            "开口破坏折唇拒绝",
        ),
        Task(
            406,
            "缺位光电码盘",
            "从正 X 方向保留零位缺口，按等分节距制孔",
            {
                "diameter": ("盘径 mm", 90),
                "bore": ("轴孔径 mm", 20),
                "plate": ("厚 mm", 3),
                "hole": ("码孔径 mm", 5),
                "pcd": ("分度直径 mm", 70),
                "divisions": ("等分数", 16),
                "skip": ("起始缺位数", 2),
            },
            index_wheel,
            "14 个码孔加一个轴孔",
            "保留不足两个码孔拒绝",
        ),
        Task(
            407,
            "偏置凸台传感器座",
            "按板左下角定位圆台并钻同心穿线孔",
            {
                "width": ("底板宽 mm", 90),
                "height": ("底板高 mm", 46),
                "plate": ("底厚 mm", 6),
                "boss": ("台径 mm", 28),
                "rise": ("凸台高 mm", 12),
                "bore": ("穿线径 mm", 14),
                "center": ("台心坐标 mm", [25, 22]),
            },
            island,
            "孔穿过凸台和底板，总高 18 mm",
            "凸台悬出拒绝",
        ),
        Task(
            408,
            "长条缝筛板实体",
            "居中排布多道平行方口筛缝，按净面积验体积",
            {
                "width": ("板宽 mm", 140),
                "height": ("板高 mm", 100),
                "plate": ("厚 mm", 5),
                "slot": ("缝长 mm", 115),
                "gap": ("缝宽 mm", 3),
                "pitch": ("节距 mm", 9),
                "count": ("道数", 10),
            },
            grille,
            "开孔面积 3450 mm²",
            "缝宽达到节距拒绝",
        ),
        Task(
            409,
            "双耳带孔连接片",
            "由端部开叉形成两臂，按各臂中线布置销孔",
            {
                "width": ("总宽 mm", 60),
                "length": ("片长 mm", 90),
                "thickness": ("厚 mm", 8),
                "gap": ("叉口宽 mm", 24),
                "depth": ("叉口深 mm", 42),
                "pin": ("销孔径 mm", 8),
                "edge": ("孔心距叉端 mm", 10),
            },
            fork,
            "两臂各 18 mm，孔距 42 mm",
            "任一销孔接触端边拒绝",
        ),
        Task(
            410,
            "偏壁矩形空心梁",
            "四壁独立给厚，贯穿减腔并回读有效截面",
            {
                "width": ("外宽 mm", 45),
                "height": ("外高 mm", 32),
                "length": ("长 mm", 180),
                "walls": ("左、右、下、上壁厚 mm", [2, 3, 4, 2]),
            },
            hollow,
            "空腔 40 × 26 mm",
            "左右或上下厚度占满截面拒绝",
        ),
    ]
