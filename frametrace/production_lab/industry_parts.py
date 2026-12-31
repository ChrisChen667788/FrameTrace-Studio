"""111–120. Editable nominal solids, orthographic drawings and DXF patterns."""

import itertools
from math import cos, degrees, dist, hypot, pi, radians, sin
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from xml.sax.saxutils import escape

from .core import Feature, Result
from .industry_common import (
    array,
    check,
    frozen,
    integer,
    number,
    rows,
    svg,
    vector,
    worksheet,
)


def mm(v):
    return number(v, "零件尺寸 mm", 0.1, 5000)


def span(d, *keys):
    return [mm(d[k]) for k in keys]


def export(d, title, make):
    from .. import cad
    from ..studio_ops.v204 import deliver

    with cad._LOCK, TemporaryDirectory(prefix="lab-nominal-") as folder:
        path = Path(folder)
        try:
            shape, volume = make()
            info = deliver(SimpleNamespace(out=path), shape, volume, "part")
        except (RuntimeError, OverflowError) as exc:
            raise ValueError("实体建立失败，检查退化面与孔壁") from exc
        files = {"parameters.json": frozen(d)}
        for name in ("part.step", "part.glb", "part.json"):
            files[name] = (path / name).read_bytes()
    return Result(
        f"{title} · STEP 回读 {info['volume_mm3']:.3f} mm³",
        info,
        ["标称实体仅作几何与演示复核。GLB 用米，参数与 STEP 用毫米，未认证制造精度。"],
        files,
    )


def box(x, y, z, w, h, t):
    from ..cad_kernel import BRepPrimAPI_MakeBox, gp_Pnt

    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), w, h, t).Shape()


def cylinder(x, y, z, r, t):
    from ..cad_kernel import _cyl

    return _cyl(x, y, z, r, t)


def cut(a, b):
    from ..studio_ops.v204 import boolean

    return boolean(a, b)


def eccentric(d):
    od, bore, t = span(d, "od", "bore", "height")
    x, y = vector(d["offset"], 2)
    check(od / 2 - hypot(x, y) - bore / 2 >= 0.1, "偏心孔超出外圆或薄壁")

    def build():
        return (
            cut(cylinder(0, 0, 0, od / 2, t), cylinder(x, y, -1, bore / 2, t + 2)),
            pi * (od**2 - bore**2) * t / 4,
        )

    return export(d, "偏心轴套", build)


def pulley(d):
    od, bore, t = span(d, "od", "bore", "width")
    grooves = []
    for line in rows(d["grooves"], "z width depth", most=8):
        z, w, h = span(line, "z", "width", "depth")
        check(z + w <= t - 0.1 and od / 2 - h - bore / 2 >= 0.1, "槽底或端部余量不足")
        grooves.append((z, w, h))
    grooves.sort()
    check(
        all(z + w + 0.1 <= n[0] for (z, w, h), n in itertools.pairwise(grooves)),
        "相邻沟槽重叠或过近",
    )

    def build():
        shape = cut(cylinder(0, 0, 0, od / 2, t), cylinder(0, 0, -1, bore / 2, t + 2))
        vol = pi * (od**2 - bore**2) * t / 4
        for z, width, depth in grooves:
            tool = cut(
                cylinder(0, 0, z, od / 2 + 1, width),
                cylinder(0, 0, z - 1, od / 2 - depth, width + 2),
            )
            shape = cut(shape, tool)
            vol -= pi * depth * (od - depth) * width
        return shape, vol

    return export(d, "矩形环槽轮", build)


def counterbore(d):
    w, h, t, small, big, depth = span(d, "w", "h", "t", "hole", "seat", "depth")
    check(big >= small + 0.2 and depth <= t - 0.1, "沉孔直径或深度不合适")
    points = []
    for p in array(d["xy"], "孔心", 1, 20):
        x, y = vector(p, 2)
        check(min(w / 2 - abs(x), h / 2 - abs(y)) >= big / 2 + 0.1, "沉孔越过板边")
        check(all(dist((x, y), other) >= big + 0.1 for other in points), "沉孔相交")
        points.append((x, y))

    def build():
        shape = box(-w / 2, -h / 2, 0, w, h, t)
        for x, y in points:
            shape = cut(shape, cylinder(x, y, -1, small / 2, t + 2))
            shape = cut(shape, cylinder(x, y, t - depth, big / 2, depth + 1))
        return shape, w * h * t - len(points) * pi / 4 * (
            (t - depth) * small**2 + depth * big**2
        )

    return export(d, "上表面沉孔板", build)


def slots(d):
    w, h, t, diam, travel, pitch = span(d, "w", "h", "t", "diameter", "travel", "pitch")
    check(
        travel + diam <= w - 0.2 and pitch >= diam + 0.1 and pitch + diam <= h - 0.2,
        "长孔和边界冲突",
    )

    def build():
        shape = box(-w / 2, -h / 2, 0, w, h, t)
        for y in [-pitch / 2, pitch / 2]:
            shape = cut(shape, box(-travel / 2, y - diam / 2, -1, travel, diam, t + 2))
            for x in [-travel / 2, travel / 2]:
                shape = cut(shape, cylinder(x, y, -1, diam / 2, t + 2))
        return shape, (w * h - 2 * (pi * diam * diam / 4 + diam * travel)) * t

    return export(d, "双长圆孔调节板", build)


def pocket(d):
    w, h, t, mx, my, depth, r = span(
        d, "width", "height", "t", "pocket_w", "pocket_h", "depth", "radius"
    )
    check(
        mx <= w - 0.2
        and my <= h - 0.2
        and depth <= t - 0.1
        and 2 * r + 0.1 <= min(mx, my),
        "腔体尺寸、圆角或底厚不合适",
    )

    def build():
        from ..studio_ops.v204 import boolean

        z = t - depth
        a, b = mx - 2 * r, my - 2 * r
        tool = boolean(
            box(-a / 2, -my / 2, z, a, my, depth + 1),
            box(-mx / 2, -b / 2, z, mx, b, depth + 1),
            "fuse",
        )
        for x in [-a / 2, a / 2]:
            for y in [-b / 2, b / 2]:
                tool = boolean(tool, cylinder(x, y, z, r, depth + 1), "fuse")
        return cut(box(-w / 2, -h / 2, 0, w, h, t), tool), w * h * t - (
            mx * my - (4 - pi) * r * r
        ) * depth

    return export(d, "圆角盲腔仪表壳", build)


def dxf(entities):
    lines = [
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
    for layer, kind, coords in entities:
        codes = {
            "LINE": [10, 20, 11, 21],
            "CIRCLE": [10, 20, 40],
            "ARC": [10, 20, 40, 50, 51],
        }[kind]
        lines.extend(
            [
                "0",
                kind,
                "100",
                "AcDbEntity",
                "8",
                layer,
                "100",
                "AcDbLine" if kind == "LINE" else "AcDbCircle",
            ]
        )
        for key, value in zip(codes, coords, strict=True):
            if key == 50:
                lines.extend(["100", "AcDbArc"])
            lines.extend([str(key), f"{value:.10f}"])
            if key in (20, 21):
                lines.extend([str(key + 10), "0.0"])
    return ("\r\n".join(lines + ["0", "ENDSEC", "0", "EOF"]) + "\r\n").encode("ascii")


def template(d):
    pcd, diam, outer, opening = span(d, "pcd", "hole", "outer", "opening")
    n = integer(d["count"], "孔数", 2, 96)
    a = number(d["phase"], "初相角", -360, 360)
    check(
        pcd + diam <= outer - 0.2
        and pcd - diam >= opening + 0.2
        and pcd * sin(pi / n) >= diam + 0.1,
        "分度孔与外缘、内孔或相邻孔相交",
    )
    points = []
    ent = [
        ("EDGE", "CIRCLE", [0, 0, outer / 2]),
        ("BORE", "CIRCLE", [0, 0, opening / 2]),
    ]
    for i in range(n):
        angle = radians(a + i * 360 / n)
        x, y = pcd * cos(angle) / 2, pcd * sin(angle) / 2
        ent.append(("MOUNT", "CIRCLE", [x, y, diam / 2]))
        points.append([i + 1, x, y])
    return Result(
        f"{n} 个等分安装孔，含内外圆",
        {"centers": points},
        files={
            "drill.dxf": dxf(ent),
            "drill.csv": worksheet(["孔号", "X mm", "Y mm"], points),
        },
    )


def profile(d):
    sections = rows(d["sections"], "diameter length", most=12)
    lengths = [mm(x["length"]) for x in sections]
    diam = [mm(x["diameter"]) for x in sections]
    hole = number(d["bore"], "孔径", 0, 5000)
    check(min(diam) > hole, "孔径不能大于或等于最小外径")
    scale = min(800 / sum(lengths), 264 / max(diam))
    xs = [80 + sum(lengths[:i]) * scale for i in range(len(lengths) + 1)]
    line = []
    for i, y in enumerate(diam):
        for x in xs[i : i + 2]:
            line.append((x, 182 - y * scale / 2))
    points = line + [(x, 364 - y) for x, y in reversed(line)]
    poly = " ".join(f"{x:.8f},{y:.8f}" for x, y in points)
    body = f'<rect width="960" height="640" fill="#f3f7fa"/><polygon points="{poly}" fill="#b4d9ea" stroke="#153e56" stroke-width="1.2"/>'
    if hole:
        body += f'<rect x="80" y="{182 - hole * scale / 2}" width="{xs[-1] - 80}" height="{hole * scale}" fill="white" stroke="#153e56"/>'
    body += '<path d="M42 182 H915" stroke="#df7f47" stroke-dasharray="10,4,2,4"/>'
    for i, (a, b) in enumerate(zip(lengths, diam, strict=True)):
        body += f'<text x="{48 + 460 * (i % 2)}" y="{412 + 31 * (i // 2)}" font-size="17">段 {i + 1}　⌀ {b:g}　L {a:g} mm</text>'
    body += f'<text x="48" y="365" font-size="20">轴向剖视　总长 {sum(lengths):.8g} mm　通孔 ⌀ {hole:g} mm</text>'
    return Result(
        f"轴向剖视图 · {len(lengths)} 段",
        {
            "length_mm": sum(lengths),
            "stations_mm": [sum(lengths[:k]) for k in range(len(xs))],
        },
        ["等比例轴向剖视示意，极小台阶应以数表为准"],
        {"profile.svg": svg("0 0 960 640", body)},
    )


def cone(d):
    large, small, h = span(d, "large", "small", "height")
    delta = (large - small) / 2
    check(delta >= 0.1, "大端须比小端至少大 0.2 mm")
    slant = hypot(h, delta)
    a = 2 * pi * delta / slant
    outer = slant * large / (2 * delta)
    inner = outer - slant
    check(outer <= 1e6, "接近圆柱，展开半径超过范围")
    ent = [("EDGE", "ARC", [0, 0, r, 0, degrees(a)]) for r in (outer, inner)]
    ent.extend(
        (
            "SEAM",
            "LINE",
            [inner * cos(q), inner * sin(q), outer * cos(q), outer * sin(q)],
        )
        for q in [0, a]
    )
    return Result(
        f"截锥展开圆心角 {degrees(a):.4g}°",
        {
            "inner_mm": inner,
            "outer_mm": outer,
            "angle_deg": degrees(a),
            "slant_mm": slant,
        },
        ["按中性层面展开，未加接缝余量"],
        {"cone.dxf": dxf(ent)},
    )


def tray(d):
    w, h, flange, t, r = span(
        d, "floor_x", "floor_y", "straight", "thickness", "radius"
    )
    ba = pi / 2 * (r + number(d["k"], "中性层系数", 0, 1) * t)
    lip = flange + ba
    path = [
        (0, -lip),
        (w, -lip),
        (w, 0),
        (w + lip, 0),
        (w + lip, h),
        (w, h),
        (w, h + lip),
        (0, h + lip),
        (0, h),
        (-lip, h),
        (-lip, 0),
        (0, 0),
    ]
    corners = [(0, 0), (w, 0), (w, h), (0, h)]
    ent = [
        (layer, "LINE", [*a, *b])
        for layer, p in [("CUT", path), ("TANGENT", corners)]
        for a, b in zip(p, p[1:] + p[:1], strict=True)
    ]
    return Result(
        f"单边弯曲展开长 {ba:.4g} mm",
        {
            "bend_allowance_mm": ba,
            "blank_mm": [w + 2 * lip, h + 2 * lip],
            "area_mm2": w * h + 2 * lip * (w + h),
        },
        [
            "90° 折弯，底面与翻边均输入直段长度。TANGENT 为底部切线，未含避让及折弯补偿试制。"
        ],
        {"tray.dxf": dxf(ent)},
    )


def panel(d):
    width, height, t, gap = span(d, "width", "height", "t", "gap")
    holes = []
    for r in rows(d["windows"], "id x y w h", most=18, key="id"):
        x, y = number(r["x"]), number(r["y"])
        w, h = span(r, "w", "h")
        check(min(x, y, width - x - w, height - y - h) >= gap, "开窗距边缘不足")
        for x1, y1, w1, h1 in holes:
            check(
                max(x1 - x - w, x - x1 - w1, y1 - y - h, y - y1 - h1) >= gap,
                "开窗重叠或净距不足",
            )
        holes.append((x, y, w, h))

    def build():
        s = box(0, 0, 0, width, height, t)
        for x, y, w, h in holes:
            s = cut(s, box(x, y, -1, w, h, t + 2))
        return s, (width * height - sum(w * h for _, _, w, h in holes)) * t

    result = export(d, "多仪表开窗面板", build)
    body = f'<rect width="{width}" height="{height}" fill="#15445b"/>'
    for part, (x, y, w, h) in zip(d["windows"], holes, strict=True):
        body += f'<g><title>{escape(part["id"])}</title><rect x="{x}" y="{height - y - h}" width="{w}" height="{h}" fill="#eef6fa"/></g>'
    result.files["front.svg"] = svg(f"0 0 {width} {height}", body)
    return result


def features():
    return [
        Feature(
            111,
            "偏心轴套实体",
            "按偏心向量切孔，回读 STEP 并剖分 GLB",
            {
                "od": ("套筒外径 mm", 64),
                "bore": ("孔径 mm", 22),
                "height": ("轴向长度 mm", 40),
                "offset": ("偏心 XY mm", [4, 7]),
            },
            eccentric,
            "读回单一有效实体，体积与截面积乘长度相符",
            "偏心造成壁厚不足时拒绝",
        ),
        Feature(
            112,
            "环槽轮实体",
            "按轴向位置切出互不重叠的矩形环槽",
            {
                "od": ("轮径 mm", 90),
                "bore": ("孔径 mm", 20),
                "width": ("轮宽 mm", 44),
                "grooves": (
                    "槽起点、宽度与深度 mm",
                    [
                        {"z": 6, "width": 8, "depth": 5},
                        {"z": 25, "width": 10, "depth": 7},
                    ],
                ),
            },
            pulley,
            "读回体积逐槽扣除环形切削量",
            "槽间重叠或切穿内孔拒绝",
        ),
        Feature(
            113,
            "带沉孔底板",
            "按板中心坐标布置上端圆柱沉孔和通孔",
            {
                "w": ("板宽 mm", 120),
                "h": ("板高 mm", 80),
                "t": ("厚度 mm", 16),
                "hole": ("通孔直径 mm", 8),
                "seat": ("沉孔直径 mm", 14),
                "depth": ("沉孔深度 mm", 5),
                "xy": ("孔心坐标 mm", [[-42, 0], [42, 0]]),
            },
            counterbore,
            "读回单实体并逐孔复算两段圆柱体积",
            "沉孔相交或切穿底板拒绝",
        ),
        Feature(
            114,
            "长孔调节板",
            "切出沿 X 方向的两个长圆孔，行程为两端圆心距离",
            {
                "w": ("板宽 mm", 140),
                "h": ("板高 mm", 85),
                "t": ("板厚 mm", 10),
                "diameter": ("端圆直径 mm", 12),
                "travel": ("调节行程 mm", 36),
                "pitch": ("孔排距 mm", 40),
            },
            slots,
            "回读扣除长方形和端圆体积的 STEP",
            "长孔相交或超出板端拒绝",
        ),
        Feature(
            115,
            "圆角盲腔壳体",
            "从上表面切圆角仪表盲腔，独立复算圆角面积",
            {
                "width": ("壳体宽 mm", 100),
                "height": ("壳体高 mm", 70),
                "t": ("总厚 mm", 24),
                "pocket_w": ("腔宽 mm", 80),
                "pocket_h": ("腔高 mm", 50),
                "depth": ("腔深 mm", 17),
                "radius": ("圆角半径 mm", 8),
            },
            pocket,
            "保留底面和四周壁，核验实体体积",
            "半径覆盖整个短边拒绝",
        ),
        Feature(
            116,
            "分度孔放样图",
            "按相位生成分层 DXF 与逐孔实坐标表",
            {
                "pcd": ("分度圆直径 mm", 110),
                "hole": ("孔径 mm", 10),
                "outer": ("外径 mm", 150),
                "opening": ("内径 mm", 60),
                "count": ("孔数", 8),
                "phase": ("首孔角度 °", 22.5),
            },
            template,
            "文件保留毫米单位及内外缘和孔的圆形实体",
            "孔间净距不足拒绝",
        ),
        Feature(
            117,
            "轴向阶梯剖视图",
            "用轴段表生成可编辑的同尺度 SVG 与轴向站点",
            {
                "sections": (
                    "直径与段长 mm",
                    [
                        {"diameter": 24, "length": 52},
                        {"diameter": 50, "length": 16},
                        {"diameter": 32, "length": 30},
                    ],
                ),
                "bore": ("通孔直径 mm，0 为实心", 12),
            },
            profile,
            "段长累积与总长一致，完整显示通孔",
            "贯穿孔径不小于最小段径时拒绝",
        ),
        Feature(
            118,
            "截锥中性层展开",
            "将大小端周长变换为同心扇环弧长，生成 DXF",
            {
                "large": ("大径 mm", 440),
                "small": ("小径 mm", 250),
                "height": ("轴向高度 mm", 300),
            },
            cone,
            "内外弧长分别等于两端周长",
            "近似圆柱或大小端倒置拒绝",
        ),
        Feature(
            119,
            "四边托盘展开",
            "按中性层系数计算直角折弯余长，分层输出外形和切线",
            {
                "floor_x": ("底部直段宽 mm", 200),
                "floor_y": ("底部直段高 mm", 120),
                "straight": ("翻边直段 mm", 24),
                "thickness": ("厚度 mm", 2),
                "radius": ("内圆角 mm", 3),
                "k": ("中性层系数", 0.42),
            },
            tray,
            "展开面积等于底面加四条折边，DXF 闭合",
            "系数不在 0 至 1 内拒绝",
        ),
        Feature(
            120,
            "多仪表面板开窗",
            "以左下角为原点复核矩形净距，生成 STEP、GLB 和标识图",
            {
                "width": ("面板宽 mm", 240),
                "height": ("面板高 mm", 120),
                "t": ("面板厚 mm", 4),
                "gap": ("轴向净距下限 mm", 5),
                "windows": (
                    "编号、左下角与开孔尺寸 mm",
                    [
                        {"id": "A", "x": 16, "y": 25, "w": 80, "h": 70},
                        {"id": "B", "x": 136, "y": 25, "w": 88, "h": 70},
                    ],
                ),
            },
            panel,
            "每个开窗口扣除体积并保留标识",
            "越界、重复编号或矩形间无足够轴向隔离拒绝",
        ),
    ]
