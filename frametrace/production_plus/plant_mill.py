"""Dry-basis and water balances for an offline process explanation."""

import math
from itertools import pairwise

from ..production_lab.industry_common import (
    array,
    check,
    number,
    positive,
    rows,
    worksheet,
)
from .base import Result, Task


def pct(x):
    return number(x, "百分比", 0, 100) / 100


def recycle(d):
    feed = positive(d["fresh"])
    g = pct(d["grade"])
    check(0 < g < 1, "给矿须含两种组分")
    output = []
    for name, amount, key in [
        ("目标", feed * g, "target"),
        ("其余", feed * (1 - g), "rest"),
    ]:
        r, c = [pct(x) for x in array(d[key], "两段回收率", 2, 2)]
        denom = 1 - r * (1 - c)
        check(denom > 1e-9, "回路无法得到有限稳态")
        gross = amount / denom
        output.append(
            [name, amount, gross, gross * r * (1 - c), gross * r * c, gross * (1 - r)]
        )
    product = output[0][4] + output[1][4]
    check(product > 0, "精矿产量为零")
    return Result(
        f"最终精矿 {product:.5g} t/h",
        {
            "streams": output,
            "product_t_h": product,
            "grade_pct": 100 * output[0][4] / product,
            "recycle_t_h": output[0][3] + output[1][3],
        },
        ["固定分配率下的稳态干基账，精选尾矿全部返回粗选。"],
        {
            "return.csv": worksheet(
                [
                    "组分",
                    "新给矿 t/h",
                    "粗选给矿 t/h",
                    "返料 t/h",
                    "精矿 t/h",
                    "尾矿 t/h",
                ],
                output,
            )
        },
    )


def partition(d):
    curve = []
    for r in rows(d["bands"], "um coarse fine", 2):
        size = positive(r["um"])
        c, f = number(r["coarse"], "粗产品", 0), number(r["fine"], "细产品", 0)
        check(c + f > 0, "该粒级没有样品")
        part = 100 * c / (c + f)
        check(
            not curve or size > curve[-1][0] and part > curve[-1][1],
            "粒径和进入粗产品的比例均须递增",
        )
        curve.append([size, part])
    check(curve[0][1] <= 25 and curve[-1][1] >= 75, "缺少 25% 或 75% 的夹点")

    def cutpoint(target):
        for (a, l), (b, h) in pairwise(curve):
            if l <= target <= h:
                return a * (b / a) ** ((target - l) / (h - l))

    a, b, c = [cutpoint(n) for n in (25, 50, 75)]
    return Result(
        f"粗产品分配率 50% 对应 {b:.5g} μm",
        {"d25_um": a, "d50_um": b, "d75_um": c, "imperfection": (c - a) / (2 * b)},
        ["按同一采样时段、同一粒级的干质量比计算，在对数粒径上插值。"],
        {"partition.csv": worksheet(["粒径 μm", "进入粗产品 %"], curve)},
    )


def screens(d):
    out = []
    for r in rows(d["bins"], "id dry top lower", key="id"):
        feed = positive(r["dry"])
        a = feed * pct(r["top"])
        b = (feed - a) * pct(r["lower"])
        out.append([r["id"], feed, a, b, feed - a - b])
    feed, top, mid, fine = [math.fsum(col) for col in list(zip(*out))[1:]]
    return Result(
        f"双层筛分出三股，共 {feed:g} t/h",
        {
            "products_t_h": [top, mid, fine],
            "yield_pct": [x * 100 / feed for x in (top, mid, fine)],
            "bands": out,
        },
        ["下层截留率以该粒级穿过上层的部分为分母。"],
        {
            "screen.csv": worksheet(
                ["粒级", "进料 t/h", "上层筛上", "下层筛上", "筛下"], out
            )
        },
    )


def three(d):
    def assay(vals):
        a, b = [pct(x) for x in array(vals, "两种不重叠组分", 2, 2)]
        check(a + b <= 1, "组分之和超过 100%")
        return a, b

    feed = positive(d["rate"])
    x, y = assay(d["assay"])
    products = rows(d["products"], "id assay", 3, 3, "id")
    (a, b), (c, e), (g, h) = [assay(p["assay"]) for p in products]
    det = (a - g) * (e - h) - (b - h) * (c - g)
    check(abs(det) > 1e-10, "两组分方程退化")
    u = ((x - g) * (e - h) - (y - h) * (c - g)) / det
    v = ((y - h) * (a - g) - (x - g) * (b - h)) / det
    shares = [u, v, 1 - u - v]
    check(min(shares) >= -1e-10, "给矿组分无法由三个产品组成")
    flows = [[p["id"], max(0, s) * feed] for p, s in zip(products, shares, strict=True)]
    return Result(
        f"三产品反算合计 {sum(r[1] for r in flows):g} t/h",
        {"products_t_h": flows},
        ["两种分析组分互斥，所有品位使用同一干基。"],
        {"products.csv": worksheet(["产品", "干量 t/h"], flows)},
    )


def filter_press(d):
    mass = positive(d["feed"])
    solids = pct(d["solids"])
    cake = 1 - pct(d["moisture"])
    filtrate = pct(d["filtrate"])
    check(filtrate < solids < cake, "须满足滤液含固率 < 给浆含固率 < 滤饼含固率")
    wet = mass * (solids - filtrate) / (cake - filtrate)
    liquid = mass - wet
    return Result(
        f"湿滤饼 {wet:g} t/h，滤液 {liquid:g} t/h",
        {
            "cake_t_h": wet,
            "filtrate_t_h": liquid,
            "filtrate_solids_t_h": liquid * filtrate,
            "water_to_filtrate_t_h": liquid * (1 - filtrate),
            "capture_pct": 100 * wet * cake / (mass * solids),
        },
        ["滤饼水分按湿基质量分数计。假定无洗涤水和外部损失。"],
    )


def froth(d):
    mass = positive(d["feed"])
    metal = mass * pct(d["grade"])
    check(metal > 0, "目标组分为零")
    sample = amount = last = 0
    profile = []
    for r in rows(d["cuts"], "minute dry grade"):
        t = positive(r["minute"])
        check(t > last, "时间须递增")
        last = t
        m = positive(r["dry"])
        sample += m
        amount += m * pct(r["grade"])
        check(
            sample < mass
            and amount <= metal + 1e-10
            and sample - amount <= mass - metal + 1e-10,
            "累计精矿任一组分超出给矿或无尾矿",
        )
        profile.append([t, sample, 100 * amount / sample, 100 * amount / metal])
    return Result(
        f"累计回收率 {profile[-1][3]:.5g}%",
        {
            "curve": profile,
            "tails_g": mass - sample,
            "tail_grade_pct": 100 * max(0, metal - amount) / (mass - sample),
        },
        ["分段样品互不重复，时间取各段的结束时刻。"],
        {
            "cumulative.csv": worksheet(
                ["截至 min", "累计干量 g", "累计品位 %", "累计回收率 %"], profile
            )
        },
    )


def grinding(d):
    idle = number(d["idle"], "空载功率", 0)
    data = []
    for r in rows(d["lots"], "id minutes kwh dry", key="id"):
        t = positive(r["minutes"]) / 60
        gross = positive(r["kwh"])
        dry = positive(r["dry"])
        net = gross - idle * t
        check(net >= 0, "空载基线高于实耗")
        data.append([r["id"], dry, gross, net, net / dry])
    mass, gross, net = [math.fsum(col) for col in list(zip(*data))[1:4]]
    return Result(
        f"磨矿净单位电耗 {net / mass:.5g} kWh/t",
        {
            "net_kwh": net,
            "gross_kwh_t": gross / mass,
            "net_kwh_t": net / mass,
            "lots": data,
        },
        ["同一磨机、同一计量边界。按运行时间扣除给定空载基线。"],
        {
            "grinding.csv": worksheet(
                ["批号", "干量 t", "总电量 kWh", "净电量 kWh", "单位净耗 kWh/t"], data
            )
        },
    )


def blend(d):
    a, b = [positive(v) for v in array(d["inventory"], "两堆库存", 2, 2)]
    g, h = [pct(v) for v in array(d["grades"], "两堆品位", 2, 2)]
    lo, hi = [pct(v) for v in array(d["range"], "品位范围", 2, 2)]
    check(g < h and lo <= hi and lo <= h and hi >= g, "库存顺序或可配品位范围错误")
    low = max(0, (lo - g) / (h - g))
    high = min(1, (hi - g) / (h - g))
    # Fraction of higher-grade ore. Clamp the stock ratio onto the feasible interval.
    fraction = min(high, max(low, b / (a + b)))
    total = min(
        a / (1 - fraction) if fraction < 1 else b, b / fraction if fraction > 0 else a
    )
    return Result(
        f"最大可配干量 {total:.6g} t",
        {
            "total_t": total,
            "take_t": [total * (1 - fraction), total * fraction],
            "grade_pct": 100 * (g + fraction * (h - g)),
        },
        ["两种均质干料可连续分取，未设置批量和运输约束。"],
    )


def duplicates(d):
    threshold = number(d["limit"], "相对差上限", 0, 200)
    checks = []
    for r in rows(d["pairs"], "id first repeat", key="id"):
        a, b = pct(r["first"]), pct(r["repeat"])
        spread = 200 * abs(a - b) / (a + b) if a + b else None
        checks.append(
            [
                r["id"],
                100 * (b - a),
                spread,
                "无分母"
                if spread is None
                else "复查"
                if spread > threshold + 1e-9
                else "范围内",
            ]
        )
    return Result(
        f"{sum(x[3] != '范围内' for x in checks)} 组需查原记录",
        {"pairs": checks},
        ["相对差以双样均值为分母，双零不作相对判断。"],
        {
            "duplicates.csv": worksheet(
                ["样号", "复样减原样 百分点", "相对差 %", "状态"], checks
            )
        },
    )


def tracer(d):
    baseline = number(d["background"], "本底", 0)
    series = []
    for r in rows(d["samples"], "second concentration", least=2):
        t = number(r["second"], "时间", 0)
        y = number(r["concentration"], "浓度", baseline) - baseline
        check(not series or t > series[-1][0], "采样时刻不递增")
        series.append([t, y])
    area = m1 = 0
    for (t, p), (u, q) in pairwise(series):
        dt = u - t
        a = dt * (p + q) / 2
        area += a
        m1 += t * a + dt * dt * (p + 2 * q) / 6
    check(area > 0, "无高于本底的信号")
    mean = m1 / area
    # Exact integral of (t-mean)^2 C(t) on each linear interval.
    m2 = 0
    for (t, p), (u, q) in pairwise(series):
        dt = u - t
        x = t - mean
        m2 += dt * (
            (p + q) * x * x / 2 + dt * x * (p + 2 * q) / 3 + dt * dt * (p + 3 * q) / 12
        )
    return Result(
        f"观测窗响应重心 {mean:.5g} s",
        {"area_mg_s_l": area, "mean_s": mean, "std_s": math.sqrt(max(0, m2 / area))},
        ["假定出口流量恒定。自记录零点算起，窗口外不外推，结果不能表示未测拖尾。"],
        {
            "density.csv": worksheet(
                ["时间 s", "去本底 mg/L", "归一化响应 1/s"],
                [[t, c, c / area] for t, c in series],
            )
        },
    )


def features():
    return [
        Task(
            271,
            "粗精选闭路双组分账",
            "分组分联立求解精选尾矿全回流的稳态质量流",
            {
                "fresh": ("新给矿干量 t/h", 100),
                "grade": ("新给矿品位 %", 20),
                "target": ("目标组分在粗选、精选进入精矿的比例 %", [80, 75]),
                "rest": ("其他组分相应比例 %", [25, 20]),
            },
            recycle,
            "每一组分的新给矿等于最终精矿加尾矿",
            "组分只循环无出口拒绝",
        ),
        Task(
            272,
            "粒级分配曲线陡度",
            "按两产品同粒级干样重反算分配粒径和不完善度",
            {
                "bands": (
                    "代表粒径 μm、粗细产品同粒级质量 g",
                    [
                        {"um": 50, "coarse": 1, "fine": 3},
                        {"um": 200, "coarse": 3, "fine": 1},
                    ],
                )
            },
            partition,
            "同时求 25%、50%、75% 三个夹点",
            "缺少夹点或分配率不递增拒绝",
        ),
        Task(
            273,
            "双层筛逐级分配",
            "按每个粒级在上下两层的条件截留率分成三产品",
            {
                "bins": (
                    "粒级、干量 t/h、上下层各自截留率 %",
                    [
                        {"id": "粗", "dry": 80, "top": 75, "lower": 50},
                        {"id": "细", "dry": 20, "top": 0, "lower": 10},
                    ],
                )
            },
            screens,
            "三股产量相加还原给矿",
            "截留率越界拒绝",
        ),
        Task(
            274,
            "双品位三产品反演",
            "由两种成分分析值和总干量联立反算三个产品",
            {
                "rate": ("给矿干量 t/h", 100),
                "assay": ("给矿两成分 %", [30, 10]),
                "products": (
                    "产品和对应两成分 %",
                    [
                        {"id": "A", "assay": [60, 0]},
                        {"id": "B", "assay": [0, 50]},
                        {"id": "C", "assay": [0, 0]},
                    ],
                ),
            },
            three,
            "产品率同时满足两种成分及总量平衡",
            "分析值线性相关或算出负产量拒绝",
        ),
        Task(
            275,
            "含固滤液脱水账",
            "保留滤液中携带的干固体，联算两出口物料量",
            {
                "feed": ("入料湿量 t/h", 100),
                "solids": ("给浆含固率 %", 40),
                "moisture": ("滤饼湿基水分 %", 24),
                "filtrate": ("滤液含固率 %", 4),
            },
            filter_press,
            "水和干固体分别闭合",
            "给浆含固率在两出口范围外拒绝",
        ),
        Task(
            276,
            "浮选分段刮样累计",
            "由各时间段干样和品位生成累计回收曲线",
            {
                "feed": ("原样干量 g", 1000),
                "grade": ("原样品位 %", 20),
                "cuts": (
                    "本段结束 min、干量 g 和品位 %",
                    [
                        {"minute": 1, "dry": 100, "grade": 80},
                        {"minute": 3, "dry": 200, "grade": 40},
                    ],
                ),
            },
            froth,
            "由剩余固体和目标量还原尾矿品位",
            "累计组分超过原样拒绝",
        ),
        Task(
            277,
            "磨矿批次净单耗",
            "扣除分批运行期间空载基线，再按干吨加权",
            {
                "idle": ("空载功率 kW", 10),
                "lots": (
                    "批号、运行 min、耗电 kWh 与干矿 t",
                    [
                        {"id": "一", "minutes": 30, "kwh": 25, "dry": 2},
                        {"id": "二", "minutes": 60, "kwh": 70, "dry": 3},
                    ],
                ),
            },
            grinding,
            "总净电量除以合计干量",
            "净电耗为负拒绝",
        ),
        Task(
            278,
            "双料堆限品位配量",
            "在库存和品位区间内求最大可配干量",
            {
                "inventory": ("低品位、高品位库存 t", [100, 20]),
                "grades": ("对应品位 %", [20, 60]),
                "range": ("成料品位上下限 %", [30, 40]),
            },
            blend,
            "一堆或两堆耗尽且达到品位区间",
            "要求品位与两堆无交集拒绝",
        ),
        Task(
            279,
            "化验双样相对差",
            "并列每对原样与复样的百分点变化和均值相对差",
            {
                "limit": ("均值相对差复查界限 %", 5),
                "pairs": (
                    "样号和两次干基品位 %",
                    [
                        {"id": "S1", "first": 19, "repeat": 21},
                        {"id": "S2", "first": 0, "repeat": 0},
                    ],
                ),
            },
            duplicates,
            "双零独立标记为无分母",
            "同一编号重复拒绝",
        ),
        Task(
            280,
            "示踪记录响应重心",
            "扣除本底，对不等间隔浓度折线积分求重心和标准差",
            {
                "background": ("本底 mg/L", 1),
                "samples": (
                    "采样时刻 s 和浓度 mg/L",
                    [
                        {"second": 0, "concentration": 1},
                        {"second": 2, "concentration": 4},
                        {"second": 4, "concentration": 1},
                    ],
                ),
            },
            tracer,
            "按时间归一化后折线积分为一",
            "负净信号或时间重复拒绝",
        ),
    ]
