"""New prismatic or cylindrical solids. The preview supports Z-axis cylinders only."""

import hashlib
import itertools
import math
from pathlib import Path
from tempfile import TemporaryDirectory

from ..production_lab.industry_common import array, check, frozen, integer, worksheet
from ..production_lab.industry_parts import box, cut, cylinder, mm, span
from .base import Result, Task


def prism(points, length):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec

    outline = BRepBuilderAPI_MakePolygon()
    for x, y in points:
        outline.Add(gp_Pnt(x, y, 0))
    outline.Close()
    face = BRepBuilderAPI_MakeFace(outline.Wire()).Face()
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, length)).Shape()


def step_bytes(k, shape, path):
    from ..studio_ops.v204 import stable_nominal_step

    writer = k.STEPControl_Writer()
    levels = [(p, p.GetTraceLevel()) for p in k.Message.DefaultMessenger_s().Printers()]
    try:
        for p, level in levels:
            if level.value < k.Message_Warning.value:
                p.SetTraceLevel(k.Message_Warning)
        check(
            writer.Transfer(shape, k.STEPControl_AsIs) == k.IFSelect_RetDone
            and writer.Write(str(path)) == k.IFSelect_RetDone,
            "写入 STEP 失败",
        )
    finally:
        for p, level in levels:
            p.SetTraceLevel(level)
    return stable_nominal_step(path)


def solid(d, title, make, size, volume):
    from .. import cad
    from .. import cad_kernel as k
    from ..studio_ops.v204 import volume as mass

    with cad._LOCK, TemporaryDirectory(prefix="plant-part-") as folder:
        path = Path(folder) / "part.step"
        try:
            raw = step_bytes(k, make(), path)
            reader = k.STEPControl_Reader()
            check(
                reader.ReadFile(str(path)) == k.IFSelect_RetDone
                and reader.TransferRoots() == 1,
                "STEP 回读失败",
            )
            body = reader.OneShape()
            explorer = k.TopExp_Explorer(body, k.TopAbs_SOLID)
            check(
                explorer.More() and k.BRepCheck_Analyzer(body).IsValid(), "回读实体无效"
            )
            explorer.Next()
            check(not explorer.More(), "回读出现多个实体")
            actual = mass(body)
            bounds = k._bounds(body)
            spans = [bounds[i + 3] - bounds[i] for i in range(3)]
            check(
                math.isclose(actual, volume, rel_tol=1e-7, abs_tol=1e-8),
                "解析体积与回读不符",
            )
            check(
                all(abs(a - b) <= 1e-5 for a, b in zip(size, spans, strict=True)),
                "回读外廓尺寸偏差过大",
            )
            mesh = k.write_mesh(body, path.with_suffix(".glb"), {"kind": "part"})
            glb = path.with_suffix(".glb").read_bytes()
        except (RuntimeError, OverflowError) as exc:
            raise ValueError("几何体退化，请调整尺寸") from exc
    report = {
        "bounds_mm": bounds,
        "size_mm": spans,
        "nominal_mm": size,
        "solids": 1,
        "nominal_mm3": volume,
        "volume_mm3": actual,
        "mesh": mesh,
        "step_sha256": hashlib.sha256(raw).hexdigest(),
        "manufacturing_approved": False,
    }
    audit = worksheet(
        ["方向", "名义 mm", "回读 mm", "差值 mm"],
        [[axis, b, a, a - b] for axis, a, b in zip("XYZ", spans, size, strict=True)],
    )
    return Result(
        f"{title} · 三轴回读 {' × '.join(f'{s:g}' for s in spans)} mm",
        report,
        [
            "仅供标称几何演示。STEP 使用毫米，GLB 使用米。STEP 时间固定为占位值，不代表制造或检定结果。"
        ],
        {
            "part.step": raw,
            "part.glb": glb,
            "part.json": frozen(report),
            "parameters.json": frozen(d),
            "dimensions.csv": audit,
        },
    )


def vee(d):
    w, h, t, b, a = span(d, "width", "height", "length", "mouth", "depth")
    check(b <= w - 0.2 and a <= h - 0.1, "槽口或深度越界")
    p = [
        (0, 0),
        (w, 0),
        (w, h),
        ((w + b) / 2, h),
        (w / 2, h - a),
        ((w - b) / 2, h),
        (0, h),
    ]
    return solid(d, "V 形支座", lambda: prism(p, t), [w, h, t], (w * h - a * b / 2) * t)


def hexagon(d):
    w, b, t = span(d, "flats", "bore", "length")
    check(w >= b + 0.2, "孔径超过内切尺寸")
    r = w / math.sqrt(3)
    p = [
        (r * math.cos(i * math.pi / 3), r * math.sin(i * math.pi / 3)) for i in range(6)
    ]
    return solid(
        d,
        "六角套",
        lambda: cut(prism(p, t), cylinder(0, 0, -1, b / 2, t + 2)),
        [2 * r, w, t],
        (math.sqrt(3) / 2 * w * w - math.pi * b * b / 4) * t,
    )


def tongue(d):
    w, h, t, b, a, r = span(d, "width", "height", "length", "stem", "base", "bore")
    check(
        w >= b + 0.2 and h >= a + 0.1 and r + 0.2 <= min(b, h - a),
        "肩宽、颈高或轴孔不足",
    )
    x = (w - b) / 2
    p = [(0, 0), (w, 0), (w, a), (w - x, a), (w - x, h), (x, h), (x, a), (0, a)]
    return solid(
        d,
        "倒 T 滑键",
        lambda: cut(prism(p, t), cylinder(w / 2, (a + h) / 2, -1, r / 2, t + 2)),
        [w, h, t],
        (w * a + b * (h - a) - math.pi * r * r / 4) * t,
    )


def snap(d):
    w, h, t, a, b, l = span(d, "length", "width", "thickness", "left", "right", "reach")
    check(a < b <= h - 0.2 and 2 * l + 0.1 <= w, "卡口顺序、爪厚或中间连接尺寸错误")

    def build():
        part = cut(box(0, 0, 0, w, h, t), box(-1, (h - a) / 2, -1, l + 1, a, t + 2))
        return cut(part, box(w - l, (h - b) / 2, -1, l + 1, b, t + 2))

    return solid(d, "双端卡规", build, [w, h, t], (w * h - l * (a + b)) * t)


def staircase(d):
    a, t = span(d, "pitch", "length")
    heights = [mm(n) for n in array(d["heights"], "台阶", 2, 20)]
    check(
        all(b - a0 >= 0.1 - 1e-10 for a0, b in itertools.pairwise(heights)),
        "台阶须至少递增 0.1 mm",
    )
    w = a * len(heights)
    p = [(0, 0), (w, 0)]
    for i, h in reversed(list(enumerate(heights))):
        p.extend([((i + 1) * a, h), (i * a, h)])
    return solid(
        d, "阶梯对比块", lambda: prism(p, t), [w, heights[-1], t], sum(heights) * a * t
    )


def annulus(d):
    w, t, a, b, h = span(d, "diameter", "thickness", "inner", "outer", "depth")
    check(a + 0.2 <= b <= w - 0.2 and t >= h + 0.1, "端槽内外径或槽深越界")

    def build():
        tool = cut(
            cylinder(0, 0, t - h, b / 2, h + 1), cylinder(0, 0, t - h - 1, a / 2, h + 3)
        )
        return cut(cylinder(0, 0, 0, w / 2, t), tool)

    return solid(
        d, "端面环槽", build, [w, w, t], math.pi / 4 * (w * w * t - (b * b - a * a) * h)
    )


def split(d):
    w, b, t, s = span(d, "diameter", "bore", "length", "slit")
    check(b + 0.2 <= w and s + 0.2 <= b, "开缝过宽或套壁不足")

    def strip(r):
        y = s / 2
        return y * math.sqrt(r * r - y * y) + r * r * math.asin(y / r)

    def build():
        ring = cut(cylinder(0, 0, 0, w / 2, t), cylinder(0, 0, -1, b / 2, t + 2))
        return cut(ring, box(0, -s / 2, -1, w, s, t + 2))

    area = math.pi * (w * w - b * b) / 4 - strip(w / 2) + strip(b / 2)
    return solid(
        d, "开缝套", build, [w / 2 + math.sqrt(w * w - s * s) / 2, w, t], area * t
    )


def locator(d):
    w, h, t, p, r, z = span(d, "width", "height", "base", "pitch", "diameter", "rise")
    check(p >= r + 0.1 and p + r <= w - 0.2 and r <= h - 0.2, "销柱互碰或越过座边")

    def build():
        from ..studio_ops.v204 import boolean

        part = box(-w / 2, -h / 2, 0, w, h, t)
        for x in (-p / 2, p / 2):
            part = boolean(part, cylinder(x, 0, t, r / 2, z), "fuse")
        return part

    return solid(
        d, "双销定位座", build, [w, h, t + z], w * h * t + math.pi * r * r * z / 2
    )


def dovetail(d):
    w, h, t, a, b, z = span(d, "width", "height", "length", "mouth", "floor", "depth")
    check(
        a + 0.2 <= b <= w - 0.2 and z <= h - 0.1, "槽底须宽于槽口并保留两侧及底部材料"
    )
    p = [
        (0, 0),
        (w, 0),
        (w, h),
        ((w + a) / 2, h),
        ((w + b) / 2, h - z),
        ((w - b) / 2, h - z),
        ((w - a) / 2, h),
        (0, h),
    ]
    return solid(
        d, "燕尾母槽", lambda: prism(p, t), [w, h, t], (w * h - z * (a + b) / 2) * t
    )


def comb(d):
    a, b, h, l, t = span(d, "tooth", "opening", "back", "depth", "thickness")
    n = integer(d["count"], "齿数", 2, 24)
    w = n * a + (n - 1) * b
    p = [(0, 0), (w, 0)]
    for i in reversed(range(n)):
        x = i * (a + b)
        p.extend([(x + a, h + l), (x, h + l)])
        if i:
            p.extend([(x, h), (x - b, h)])
    return solid(
        d, "梳齿样板", lambda: prism(p, t), [w, h + l, t], (w * h + n * a * l) * t
    )


def features():
    return [
        Task(
            251,
            "V 形托座实体",
            "按槽口和深度建立纵向对称 V 形承托面",
            {
                "width": ("座宽 mm", 60),
                "height": ("座高 mm", 36),
                "length": ("挤出长度 mm", 80),
                "mouth": ("槽口宽 mm", 40),
                "depth": ("槽深 mm", 20),
            },
            vee,
            "截面扣除三角形后与回读体积一致",
            "槽尖穿底拒绝",
        ),
        Task(
            252,
            "六角通孔套规",
            "按对边距生成正六边形外廓与圆形通孔",
            {
                "flats": ("对边距 mm", 24),
                "bore": ("通孔直径 mm", 16),
                "length": ("套长 mm", 20),
            },
            hexagon,
            "对角距等于对边距的 2/√3 倍",
            "内孔触及平面拒绝",
        ),
        Task(
            253,
            "带轴孔倒 T 滑键",
            "在倒 T 截面的颈部中心沿 Z 开孔",
            {
                "width": ("总宽 mm", 42),
                "height": ("总高 mm", 30),
                "length": ("滑键长 mm", 60),
                "stem": ("颈宽 mm", 20),
                "base": ("底厚 mm", 10),
                "bore": ("轴孔直径 mm", 12),
            },
            tongue,
            "两段矩形减轴孔的体积吻合",
            "穿出颈部拒绝",
        ),
        Task(
            254,
            "双端开口卡规",
            "将一件平板的两端切成不同跨距的对称卡口",
            {
                "length": ("总长 mm", 90),
                "width": ("总宽 mm", 48),
                "thickness": ("厚 mm", 8),
                "left": ("左跨距 mm", 30),
                "right": ("右跨距 mm", 30.2),
                "reach": ("伸入深度 mm", 22),
            },
            snap,
            "分别扣除两个卡口且中部相连",
            "跨距倒置或卡口相通拒绝",
        ),
        Task(
            255,
            "多档高度对比块",
            "输入各档相对同一底面的绝对高度建立台阶",
            {
                "pitch": ("每档宽 mm", 12),
                "length": ("纵深 mm", 25),
                "heights": ("高度序列 mm", [5, 10, 15, 20]),
            },
            staircase,
            "总宽等于档数乘单档宽",
            "高度不递增拒绝",
        ),
        Task(
            256,
            "端面环槽定位盘",
            "从圆盘上端面切同心环形盲槽",
            {
                "diameter": ("盘径 mm", 80),
                "thickness": ("盘厚 mm", 12),
                "inner": ("槽内径 mm", 40),
                "outer": ("槽外径 mm", 60),
                "depth": ("槽深 mm", 4),
            },
            annulus,
            "保留中心凸台与槽底",
            "槽穿底或外壁过薄拒绝",
        ),
        Task(
            257,
            "单侧开缝套环",
            "从轴线向正 X 开缝，按两段圆弧积分扣除材料",
            {
                "diameter": ("外径 mm", 60),
                "bore": ("内径 mm", 42),
                "length": ("套长 mm", 22),
                "slit": ("缝宽 mm", 6),
            },
            split,
            "回读 X 跨距计入开缝后的圆弧端点",
            "缝宽达到内径拒绝",
        ),
        Task(
            258,
            "双销定位检座",
            "在矩形座顶面融合一对等高的圆柱定位销",
            {
                "width": ("座宽 mm", 120),
                "height": ("座深 mm", 44),
                "base": ("座厚 mm", 15),
                "pitch": ("销距 mm", 80),
                "diameter": ("销径 mm", 14),
                "rise": ("销高 mm", 22),
            },
            locator,
            "销和座融合为单实体且总高一致",
            "销柱相交拒绝",
        ),
        Task(
            259,
            "燕尾导轨母槽",
            "沿 Z 建立内宽外窄的梯形导向槽",
            {
                "width": ("座宽 mm", 70),
                "height": ("座高 mm", 32),
                "length": ("导轨长 mm", 120),
                "mouth": ("槽口宽 mm", 30),
                "floor": ("槽底宽 mm", 42),
                "depth": ("槽深 mm", 16),
            },
            dovetail,
            "扣除梯形棱柱后外廓不变",
            "槽底窄于槽口拒绝",
        ),
        Task(
            260,
            "梳齿节距样板",
            "用齿数、齿宽与齿隙生成有连续背板的梳齿",
            {
                "tooth": ("齿宽 mm", 3),
                "opening": ("齿隙 mm", 5),
                "back": ("背高 mm", 10),
                "depth": ("齿长 mm", 18),
                "thickness": ("板厚 mm", 4),
                "count": ("齿数", 8),
            },
            comb,
            "总宽包括比齿数少一个的齿隙",
            "不足两齿或齿数超限拒绝",
        ),
    ]
