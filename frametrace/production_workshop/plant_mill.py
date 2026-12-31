"""Mineral processing demonstrations. All mass balances use explicit dry basis."""

import math

from ..production_lab.industry_common import array, check, number, positive, rows, text
from .base import Task
from .plant_common import equal, fraction, nonneg, pct, sheet


def reclaim(d):
    dry = positive(d["dry"])
    solids = fraction(d["solids"])
    recovery = pct(d["capture"])
    demand = nonneg(d["demand"])
    water = dry * (1 - solids) / solids
    available = water * recovery
    returned = min(available, demand)
    makeup = demand - returned
    purge = available - returned
    lost = water - available
    entries = [
        ("尾矿带水", water),
        ("可回收", available),
        ("实际回用", returned),
        ("另存", purge),
        ("未收回", lost),
        ("外部补水", makeup),
    ]
    return sheet(
        "reclaim",
        "尾矿回水分配",
        f"回用 {returned:.6g} m³/h，补水 {makeup:.6g} m³/h",
        {
            "return_m3h": returned,
            "makeup_m3h": makeup,
            "surplus_m3h": purge,
            "lost_m3h": lost,
            "water_m3h": water,
        },
        "尾矿固含按湿基质量分数，水密度取 1 t/m³。超过用水需求的部分单列。",
        ["项目", "流量 m³/h"],
        entries,
        bars=("m³/h", entries[2:]),
    )


def thicken(d):
    feed = positive(d["slurry"])
    f, u, o = [pct(d[k]) for k in ["feed", "under", "over"]]
    check(o < f < u, "需满足溢流固含 < 给料固含 < 底流固含")
    under = feed * (f - o) / (u - o)
    over = feed - under
    capture = 100 * under * u / (feed * f)
    loads = [
        [name, mass, mass * c, mass * (1 - c)]
        for name, mass, c in [("进料", feed, f), ("底流", under, u), ("溢流", over, o)]
    ]
    return sheet(
        "thickener",
        "浓密机两产品分流",
        f"底流 {under:.6g} t/h，固体捕集率 {capture:.6g}%",
        {
            "under_t_h": under,
            "over_t_h": over,
            "capture_pct": capture,
            "streams": loads,
        },
        "连续稳态，两股输出均允许夹带固体。各固含量为湿基。",
        ["流股", "湿量 t/h", "干量 t/h", "水 t/h"],
        loads,
        bars=("湿量 t/h", [(r[0], r[1]) for r in loads]),
    )


def sampler(d):
    table = []
    for r in rows(d["cuts"], "id seconds rate moisture grade", key="id"):
        mass = positive(r["seconds"]) * positive(r["rate"]) / 3600
        dry = mass * (1 - pct(r["moisture"]))
        check(dry > 0, "样段无干固体")
        table.append([r["id"], mass, dry, dry * pct(r["grade"])])
    dry = math.fsum(r[2] for r in table)
    mineral = math.fsum(r[3] for r in table)
    grade = 100 * mineral / dry
    return sheet(
        "cuts",
        "皮带分段综合品位",
        f"加权品位 {grade:.6g}%",
        {"grade_pct": grade, "dry_t": dry, "mineral_t": mineral, "cuts": table},
        "每段流量恒定，取样代表各段湿矿。先折干再加权。",
        ["样段", "湿 t", "干 t", "有价组分 t"],
        table,
        bars=("t", [("干矿", dry), ("有价组分", mineral)]),
    )


def liberation(d):
    tab = []
    for r in rows(d["classes"], "name mass grade free", key="name"):
        total = positive(r["mass"])
        target = total * pct(r["grade"])
        free = target * pct(r["free"])
        tab.append([r["name"], total, target, free, target - free])
    amount = math.fsum(x[2] for x in tab)
    check(amount > 0, "样品不含目标组分")
    liberated = math.fsum(x[3] for x in tab)
    rate = 100 * liberated / amount
    return sheet(
        "free",
        "矿物解离质量账",
        f"目标矿物解离率 {rate:.6g}%",
        {
            "liberation_pct": rate,
            "free_g": liberated,
            "locked_g": amount - liberated,
            "classes": tab,
        },
        "解离率以该粒级目标矿物质量为分母，不能直接当作选矿回收率。",
        ["粒级", "样重 g", "目标 g", "单体 g", "连生 g"],
        tab,
        bars=("目标矿物 g", [("单体", liberated), ("连生", amount - liberated)]),
    )


def bypass(d):
    wf = positive(d["water_feed"])
    wu = nonneg(d["water_under"])
    check(wu < wf, "底流水不得达到或超过给矿总水量")
    ratio = wu / wf
    tab = []
    anomalies = []
    for band in rows(d["bands"], "um feed under"):
        size = positive(band["um"])
        feed = positive(band["feed"])
        under = nonneg(band["under"])
        check(
            under <= feed and (not tab or size > tab[-1][0]),
            "粒径须递增，底流干量不可超过给矿",
        )
        actual = under / feed
        corrected = (actual - ratio) / (1 - ratio)
        if corrected < -1e-10:
            anomalies.append(size)
        tab.append([size, 100 * actual, 100 * corrected])
    return sheet(
        "bypass",
        "分级旁路修正",
        f"水分配率 {ratio * 100:.6g}%，负修正 {len(anomalies)} 级",
        {"water_pct": ratio * 100, "series": tab, "negative_um": anomalies},
        "假设细粒随水旁路。负值原样保留，需复核样品代表性和模型条件。",
        ["粒径 μm", "表观 %", "修正 %"],
        tab,
        bars=("修正分配率 %", [(f"{x:.4g} μm", c) for x, _, c in tab[:6]]),
    )


def wash(d):
    retained = positive(d["held"])
    level = positive(d["initial"])
    original = level * retained
    tab = []
    removed = 0
    for index, amount in enumerate(array(d["rinse"], "分段洗水", 1, 20), 1):
        water = positive(amount)
        level = level * retained / (retained + water)
        removed += level * water
        tab.append([index, water, level, level * water, retained * level])
    check(equal(original, removed + retained * level), "洗涤账不闭合")
    return sheet(
        "wash",
        "滤饼多段清水洗涤",
        f"残液浓度 {level:.6g} g/L",
        {
            "final_g_l": level,
            "removed_g": removed,
            "held_g": level * retained,
            "stages": tab,
        },
        "各段加入无溶质水，完全混合后滤至同一持液体积，忽略吸附和反应。",
        ["段次", "洗水 L", "残液 g/L", "排出 g", "残留 g"],
        tab,
        bars=("g", [("初始", original), ("排出", removed), ("残留", level * retained)]),
    )


def tracer(d):
    source, one, two = [nonneg(d[k]) for k in ("mixed", "first", "second")]
    flow = positive(d["total"])
    check(
        not equal(one, two) and min(one, two) <= source <= max(one, two),
        "混合浓度须落在不同的源浓度之间",
    )
    left = flow * (source - two) / (one - two)
    right = flow - left
    data = [("水源一", one, left), ("水源二", two, right), ("混合", source, flow)]
    return sheet(
        "mix-origin",
        "双水源示踪反推",
        f"一号水源 {left:.6g} m³/h",
        {"first_m3h": left, "second_m3h": right, "mix_g_h": flow * source},
        "守恒示踪物、等温且体积可加。浓度 mg/L 与 g/m³ 数值相同。",
        ["位置", "浓度 mg/L", "流量 m³/h"],
        data,
        bars=("m³/h", [(a, c) for a, b, c in data]),
    )


def cells(d):
    flow = positive(d["total"])
    result = []
    for r in rows(d["trains"], "name tanks fill percent", 1, 6, key="name"):
        volume = math.fsum(
            positive(v) for v in array(r["tanks"], "串联槽体", 1, 48)
        ) * fraction(r["fill"])
        share = fraction(r["percent"])
        result.append(
            [
                text(r["name"], limit=8),
                share * 100,
                volume,
                flow * share,
                60 * volume / (flow * share),
            ]
        )
    check(equal(math.fsum(row[1] for row in result), 100), "并行分流比例须合计 100%")
    shortest = min(result, key=lambda row: row[-1])
    mean = 60 * math.fsum(row[2] for row in result) / flow
    return sheet(
        "tanks",
        "并列浮选槽停留时间",
        f"最短支路 {shortest[0]} 为 {shortest[-1]:.6g} min",
        {"min_minutes": shortest[-1], "weighted_minutes": mean, "paths": result},
        "液体充填率为各列给定值。忽略泡沫排出与支路返混，只比较名义停留时间。",
        ["列", "占比 %", "有效 m³", "流量 m³/h", "时间 min"],
        result,
        bars=("min", [(r[0], r[-1]) for r in result]),
    )


def slurry(d):
    dry = positive(d["dry"])
    solids = fraction(d["solids"])
    liquid = positive(d["liquid_density"])
    tab = []
    for r in rows(d["minerals"], "name share density", key="name"):
        mass = dry * fraction(r["share"])
        tab.append([r["name"], mass, mass / positive(r["density"])])
    check(equal(math.fsum(x[1] for x in tab), dry), "矿物质量份额须合计 100%")
    solid_vol = math.fsum(x[2] for x in tab)
    water = dry * (1 - solids) / solids
    vol = water / liquid + solid_vol
    density = (dry + water) / vol
    return sheet(
        "density",
        "多矿物矿浆密度正算",
        f"理论矿浆密度 {density:.6g} t/m³",
        {
            "density_t_m3": density,
            "flow_m3h": vol,
            "solid_m3h": solid_vol,
            "liquid_m3h": water / liquid,
            "streams": tab,
        },
        "体积可加，按各矿物干基质量分别除以真密度，不计夹气。",
        ["物料", "质量 t/h", "体积 m³/h"],
        [*tab, ["液相", water, water / liquid]],
        bars=("m³/h", [("固相", solid_vol), ("液相", water / liquid), ("矿浆", vol)]),
    )


def pond(d):
    floor = nonneg(d["base"])
    capacity = positive(d["capacity"])
    inventory = number(d["initial"], "期初", floor, capacity)
    surface = positive(d["surface"])
    out = []
    unmet = spill = 0
    for j, r in enumerate(rows(d["periods"], "rain loss incoming demand"), 1):
        rain = surface * nonneg(r["rain"]) / 1000
        loss = surface * nonneg(r["loss"]) / 1000
        available = inventory + rain + nonneg(r["incoming"]) - loss
        check(available >= floor, "蒸发后低于保有水量，需复核假设")
        demand = nonneg(r["demand"])
        served = min(demand, available - floor)
        shortage = demand - served
        overflow = max(0, available - served - capacity)
        inventory = available - served - overflow
        unmet += shortage
        spill += overflow
        out.append([j, rain, loss, served, shortage, overflow, inventory])
    return sheet(
        "pond",
        "回水池分期调蓄",
        f"期末 {inventory:.6g} m³，缺水 {unmet:.6g} m³",
        {
            "final_m3": inventory,
            "unmet_m3": unmet,
            "overflow_m3": spill,
            "periods": out,
        },
        "固定水面面积。期内先净入水、再供水、最后结算溢流，期间峰值未建模。",
        ["期", "雨 m³", "蒸 m³", "供 m³", "缺 m³", "溢 m³", "末 m³"],
        out,
        bars=("m³", [("期末库存", inventory), ("缺口", unmet), ("溢流", spill)]),
    )


def features():
    return [
        Task(
            421,
            "尾矿回水与补水",
            "在已知回收比例下，按需求封顶回用并列出余量",
            {
                "dry": ("尾矿干量 t/h", 25),
                "solids": ("湿基固含 %", 20),
                "capture": ("水回收比例 %", 60),
                "demand": ("本段需水量 m³/h", 100),
            },
            reclaim,
            "回水 60 m³/h，补水 40 m³/h",
            "固含为零拒绝",
        ),
        Task(
            422,
            "浓密机底流反算",
            "由进料量及三处固含闭合溢流、底流和捕集率",
            {
                "slurry": ("湿进料 t/h", 110),
                "feed": ("进料固含 %", 30),
                "under": ("底流固含 %", 55),
                "over": ("溢流固含 %", 5),
            },
            thicken,
            "底流、溢流各 55 t/h",
            "底流不浓于给料拒绝",
        ),
        Task(
            423,
            "皮带取样分段合样",
            "按各段时长与瞬时湿量折算实际干重，再算综合品位",
            {
                "cuts": (
                    "编号、秒、湿 t/h、水分 %、干基品位 %",
                    [
                        {
                            "id": "A",
                            "seconds": 1800,
                            "rate": 100,
                            "moisture": 20,
                            "grade": 10,
                        },
                        {
                            "id": "B",
                            "seconds": 900,
                            "rate": 100,
                            "moisture": 20,
                            "grade": 40,
                        },
                    ],
                )
            },
            sampler,
            "合样干重 60 t，品位 20%",
            "没有干重的样段拒绝",
        ),
        Task(
            424,
            "目标矿物单体解离账",
            "分别核对粒级内单体目标与连生目标质量",
            {
                "classes": (
                    "粒级、质量 g、品位 %、目标解离 %",
                    [
                        {"name": "粗", "mass": 100, "grade": 60, "free": 50},
                        {"name": "细", "mass": 200, "grade": 20, "free": 75},
                    ],
                )
            },
            liberation,
            "单体 60 g，连生目标矿物 40 g",
            "目标矿物总质量为零拒绝",
        ),
        Task(
            425,
            "旋流器旁路分配修正",
            "以底流水分配率修正表观分级，负项保留预警",
            {
                "water_feed": ("给料水 t/h", 80),
                "water_under": ("底流水 t/h", 20),
                "bands": (
                    "粒径 μm、入料与底流干量 t/h",
                    [
                        {"um": 15, "feed": 10, "under": 1},
                        {"um": 75, "feed": 20, "under": 14},
                    ],
                ),
            },
            bypass,
            "修正后两级为 -20%、60%",
            "全部水进底流拒绝",
        ),
        Task(
            426,
            "滤饼分次洗涤残液",
            "各次充分混合后排液，核对溶质去向与余额",
            {
                "held": ("持液量 L", 10),
                "initial": ("初浓度 g/L", 8),
                "rinse": ("逐次洗水 L", [10, 10, 10]),
            },
            wash,
            "残液浓度 1 g/L，去除量 70 g",
            "任一洗水量非正拒绝",
        ),
        Task(
            427,
            "混合水源份额追溯",
            "用两源和混合液示踪物浓度反推分支流量",
            {
                "first": ("一号浓度 mg/L", 20),
                "second": ("二号浓度 mg/L", 80),
                "mixed": ("混合浓度 mg/L", 35),
                "total": ("合流 m³/h", 120),
            },
            tracer,
            "两来源各 90 和 30 m³/h",
            "两源浓度相同拒绝",
        ),
        Task(
            428,
            "并列浮选槽水力停留",
            "以各列充填率修正串联槽容积并检查流量加权时间",
            {
                "total": ("矿浆量 m³/h", 120),
                "trains": (
                    "列名、各槽 m³、填充 %、流量占比 %",
                    [
                        {"name": "甲", "tanks": [8, 8], "fill": 75, "percent": 50},
                        {"name": "乙", "tanks": [6, 6], "fill": 75, "percent": 50},
                    ],
                ),
            },
            cells,
            "名义停留 12 和 9 分钟，均值 10.5",
            "分流比总和错误拒绝",
        ),
        Task(
            429,
            "复合矿物浆体体积",
            "按矿物真密度分别算体积，合并水量和湿基密度",
            {
                "dry": ("干量 t/h", 100),
                "solids": ("质量固含 %", 50),
                "liquid_density": ("液体密度 t/m³", 1),
                "minerals": (
                    "矿物、干基占比 %、密度 t/m³",
                    [
                        {"name": "甲", "share": 60, "density": 3},
                        {"name": "乙", "share": 40, "density": 2},
                    ],
                ),
            },
            slurry,
            "固相 40 m³/h，矿浆 140 m³/h",
            "组成份额不闭合拒绝",
        ),
        Task(
            430,
            "回水池分期调蓄",
            "核对各期降雨蒸发、供水缺口和期末溢流",
            {
                "base": ("保有量 m³", 10),
                "capacity": ("最大库存 m³", 100),
                "initial": ("期初库存 m³", 50),
                "surface": ("水面 m²", 1000),
                "periods": (
                    "雨 mm、蒸发 mm、来水和需求 m³",
                    [
                        {"rain": 6, "loss": 1, "incoming": 80, "demand": 20},
                        {"rain": 0, "loss": 0, "incoming": 10, "demand": 120},
                    ],
                ),
            },
            pond,
            "溢流 15、缺水 20、期末 10 m³",
            "初始库存超容量拒绝",
        ),
    ]
