"""Plant history and metering examples. No live equipment or operating setpoints."""

import math
from itertools import pairwise

from ..production_lab.industry_common import array, check, number, positive, rows, text
from .base import Task
from .plant_common import nonneg, pct, sheet


def extraction(d):
    steam = positive(d["steam"])
    bleed = positive(d["bleed"])
    inlet, mid, exit_h, back = [
        nonneg(d[k]) for k in ("inlet", "extract", "exhaust", "return_h")
    ]
    check(
        bleed < steam and inlet > mid > exit_h and mid > back,
        "抽汽不能耗尽主流，焓值次序须符合能量流向",
    )
    before = steam * (inlet - mid)
    after = (steam - bleed) * (mid - exit_h)
    shaft = before + after
    heat = bleed * (mid - back)
    parts = [("抽汽前段", before), ("抽汽后段", after), ("对外供热", heat)]
    return sheet(
        "turbine",
        "抽汽机组热账",
        f"轴功率 {shaft:.6g} kW，供热 {heat:.6g} kW",
        {
            "shaft_kw": shaft,
            "heat_kw": heat,
            "first_kw": before,
            "second_kw": after,
            "exhaust_kg_s": steam - bleed,
        },
        "以实测进出口比焓作稳态绝热复算，忽略机械损失，不推算发电机端实发电功率。",
        ["分段", "功率 kW"],
        parts,
        bars=("kW", parts),
    )


def boiler(d):
    fuel = positive(d["fuel"]) * positive(d["lhv"])
    dry = positive(d["steam"])
    purge = nonneg(d["purge"])
    steam, water, loss = [nonneg(d[k]) for k in ("output", "input", "drain")]
    check(steam > water and (purge == 0 or loss >= water), "蒸汽焓升或排污焓差无效")
    useful = dry * (steam - water)
    drain = purge * (loss - water)
    residual = fuel - useful - drain
    efficiency = 100 * useful / fuel
    table = [
        ("燃料输入", fuel),
        ("蒸汽有效", useful),
        ("排污带走", drain),
        ("余项", residual),
    ]
    return sheet(
        "boiler",
        "锅炉正平衡热账",
        f"按低位热值计 {efficiency:.6g}%，余项 {residual:.6g} kW",
        {
            "effective_pct": efficiency,
            "steam_kw": useful,
            "purge_kw": drain,
            "residual_kw": residual,
            "needs_review": residual < 0,
        },
        "有效热仅计蒸汽，相同给水焓为基准。负余项保留，需复核热值口径及边界。",
        ["项目", "kW"],
        table,
        bars=("kW", table),
    )


def heater(d):
    cold = positive(d["flow"])
    start, end, steam = [nonneg(d[k]) for k in ("inlet", "outlet", "bleed")]
    check(start < end < steam, "给水出口焓应处于两路进口之间")
    draw = cold * (end - start) / (steam - end)
    total = cold + draw
    values = [
        ["低焓侧", cold, start, cold * start],
        ["抽汽", draw, steam, draw * steam],
        ["汇流", total, end, total * end],
    ]
    return sheet(
        "heater",
        "混合加热器抽汽量",
        f"混合后 {total:.6g} kg/s，其中抽汽 {draw:.6g} kg/s",
        {"bleed_kg_s": draw, "out_kg_s": total, "share_pct": 100 * draw / total},
        "直接接触式稳态混合，忽略散热、排气和额外疏水。",
        ["流股", "kg/s", "kJ/kg", "kW"],
        values,
        bars=("kg/s", [(x, y) for x, y, *_ in values]),
    )


def cooler(d):
    flow = positive(d["flow"])
    tin, tout, sat = [
        number(d[k], "温度 °C", -100, 400) for k in ("inlet", "outlet", "sat")
    ]
    check(tin < tout < sat, "冷却水须升温且出口低于凝结温度")
    duty = flow * positive(d["cp"]) * (tout - tin)
    terminal = sat - tout
    logmean = (tout - tin) / math.log1p((tout - tin) / terminal)
    conductance = duty / logmean
    table = [
        ("放热功率", duty, "kW"),
        ("出口端差", terminal, "K"),
        ("对数平均温差", logmean, "K"),
        ("表观 UA", conductance, "kW/K"),
    ]
    return sheet(
        "condenser",
        "凝汽器端差与传热能力",
        f"端差 {terminal:.6g} K，表观 UA {conductance:.6g} kW/K",
        {
            "duty_kw": duty,
            "terminal_k": terminal,
            "lmtd_k": logmean,
            "ua_kw_k": conductance,
        },
        "按等温凝结、冷却水定比热计算。忽略过冷段与空气漏入。",
        ["量", "数值", "单位"],
        table,
        bars=(
            "K",
            [("入口温差", sat - tin), ("对数平均", logmean), ("出口端差", terminal)],
        ),
    )


def moisture(d):
    liquid, vapor, h = [nonneg(d[k]) for k in ("liquid", "vapor", "actual")]
    total = positive(d["flow"])
    check(vapor > liquid and liquid <= h <= vapor, "仅允许同一压力下的饱和两相区")
    quality = (h - liquid) / (vapor - liquid)
    mass = quality * total
    tab = [("汽相", mass, vapor), ("液相", total - mass, liquid)]
    return sheet(
        "quality",
        "湿蒸汽干度拆分",
        f"干度 {quality * 100:.6g}%",
        {"dryness_pct": 100 * quality, "vapor_kg_s": mass, "liquid_kg_s": total - mass},
        "饱和焓由同一压力下的物性记录提供，不外推到过热或过冷区。",
        ["相", "质量流量 kg/s", "比焓 kJ/kg"],
        tab,
        bars=("kg/s", [(a, b) for a, b, _ in tab]),
    )


def state(row):
    p = positive(row["p"])
    t = number(row["t"], "温度 °C", -273.14, 2000) + 273.15
    z = positive(row["z"])
    return p / (z * t)


def reference(d):
    (ref,) = rows([d["reference"]], "p t z")
    return state(ref)


def gas(d):
    ratio = reference(d)
    table = []
    for r in rows(d["readings"], "id volume p t z", key="id"):
        actual = positive(r["volume"])
        correction = state(r) / ratio
        table.append([r["id"], actual, correction, actual * correction])
    measured = math.fsum(row[1] for row in table)
    total = math.fsum(row[3] for row in table)
    return sheet(
        "gas",
        "气体分段参比体积",
        f"折至指定参比态 {total:.6g} m³",
        {"reference_m3": total, "meter_m3": measured, "segments": table},
        "压力必须为同单位绝压，温度输入摄氏度，z 为压缩因子。参比态由用户指定。",
        ["段", "工况 m³", "系数", "参比 m³"],
        table,
        bars=("m³", [("工况表示数", measured), ("折算参比", total)]),
    )


def oil(d):
    table = []
    for r in rows(d["lots"], "name mass water sediment density", key="name"):
        water = pct(r["water"])
        sediment = pct(r["sediment"])
        check(water + sediment <= 1, "水与杂质质量分数相加超过 100%")
        mass = positive(r["mass"])
        net = mass * (1 - (water + sediment))
        check(net >= 0, "净量为负")
        table.append(
            [
                r["name"],
                mass,
                mass * water,
                mass * sediment,
                net,
                net / positive(r["density"]),
            ]
        )
    gross, w, s, net, volume = [math.fsum(row[k] for row in table) for k in range(1, 6)]
    return sheet(
        "oil",
        "原油净量分批核对",
        f"净油 {net:.6g} t，对应 {volume:.6g} m³",
        {"oil_t": net, "water_t": w, "solids_t": s, "oil_m3": volume, "lots": table},
        "水、沉积物分别以毛质量为分母，净油密度按各批相同参考条件提供。",
        ["批", "毛 t", "水 t", "沉积 t", "净 t", "净 m³"],
        table,
        bars=("t", [("毛量", gross), ("净油", net), ("水", w), ("沉积", s)]),
    )


def tank(d):
    tab = []
    for row in array(d["table"], "罐容表", 2):
        h, v = [nonneg(x) for x in array(row, "液位容积", 2, 2)]
        check(not tab or h > tab[-1][0] and v > tab[-1][1], "液位与累计罐容必须递增")
        tab.append([h, v])
    out = []
    for key in ["start", "finish"]:
        lev = number(d[key], "液位", tab[0][0], tab[-1][0])
        for (lo, a), (hi, b) in pairwise(tab):
            if lo <= lev <= hi:
                out.append([lev, lo, hi, a + (lev - lo) / (hi - lo) * (b - a)])
                break
    delta = out[1][-1] - out[0][-1]
    return sheet(
        "tank",
        "罐容表插值收发",
        f"罐内体积净变动 {delta:.6g} m³",
        {"change_m3": delta, "levels": out},
        "按给定罐容表区间线性插值，不做温度或浮顶补偿。正号为净入。",
        ["液位 mm", "区间起", "区间止", "容积 m³"],
        out,
        bars=("m³", [("期初", out[0][-1]), ("期末", out[1][-1]), ("变动", delta)]),
    )


def linepack(d):
    ref = reference(d)
    table = []
    for r in rows(d["pipes"], "id bore length before after", key="id"):
        volume = positive(r["length"]) * math.pi * (positive(r["bore"]) / 2000) ** 2
        start, end = [
            volume * state(x) / ref for x in rows([r["before"], r["after"]], "p t z")
        ]
        table.append([r["id"], volume, start, end, end - start])
    begin, stop, change = [math.fsum(x[i] for x in table) for i in [2, 3, 4]]
    return sheet(
        "linepack",
        "分段管存量变化",
        f"折算管存变动 {change:.6g} m³",
        {"before_m3": begin, "after_m3": stop, "change_m3": change, "pipes": table},
        "每段按代表绝压、温度和压缩因子折至同一参比态。非沿线流场计算。",
        ["段", "几何容积", "期初参比 m³", "期末参比 m³", "变化 m³"],
        table,
        bars=("参比 m³", [("期初", begin), ("期末", stop), ("净变动", change)]),
    )


def fuel(d):
    table = []
    for r in rows(d["fuels"], "name volume lhv", 1, 6, key="name"):
        volume = positive(r["volume"])
        heat = nonneg(r["lhv"])
        table.append([text(r["name"], limit=8), volume, heat, volume * heat])
    total = math.fsum(row[-1] for row in table)
    check(total > 0, "各批均无热量贡献")
    mean = total / math.fsum(row[1] for row in table)
    return sheet(
        "fuel",
        "燃气混供热值对账",
        f"混合低位热值 {mean:.6g} MJ/m³",
        {
            "lhv_mj_m3": mean,
            "sum_mj": total,
            "mwh_thermal": total / 3600,
            "fuels": table,
        },
        "全部体积与体积热值需使用同一参比态及干湿口径。热量折算不代表发电量。",
        ["来源", "参比 m³", "低位 MJ/m³", "热量 MJ"],
        table,
        bars=("MJ", [(r[0], r[-1]) for r in table]),
    )


def features():
    ref = ("参比绝压 kPa、温度 °C、压缩因子", {"p": 100, "t": 20, "z": 1})
    return [
        Task(
            431,
            "抽汽机组分段焓降",
            "抽汽后按剩余质量流量复算轴功率，对外供热另列",
            {
                "steam": ("主蒸汽 kg/s", 10),
                "bleed": ("抽汽 kg/s", 2),
                "inlet": ("进口比焓 kJ/kg", 3400),
                "extract": ("抽汽比焓 kJ/kg", 2900),
                "exhaust": ("排汽比焓 kJ/kg", 2587.5),
                "return_h": ("凝结回水比焓 kJ/kg", 900),
            },
            extraction,
            "轴功率 7500、供热 4000 kW",
            "抽汽达到主汽量拒绝",
        ),
        Task(
            432,
            "锅炉正平衡有效热",
            "按热值输入、给水、蒸汽和排污收支保留余项",
            {
                "fuel": ("燃料 kg/s", 1),
                "lhv": ("低位热值 kJ/kg", 20000),
                "steam": ("产汽 kg/s", 6),
                "purge": ("排污 kg/s", 0.5),
                "output": ("蒸汽焓 kJ/kg", 3100),
                "input": ("给水焓 kJ/kg", 300),
                "drain": ("排污焓 kJ/kg", 900),
            },
            boiler,
            "有效率 84%，余项 2900 kW",
            "蒸汽焓不高于给水焓拒绝",
        ),
        Task(
            433,
            "混合加热器抽汽反演",
            "以两股流量和总焓守恒反算抽汽与混合出水量",
            {
                "flow": ("低焓侧 kg/s", 20),
                "inlet": ("低焓侧 kJ/kg", 400),
                "outlet": ("出口 kJ/kg", 600),
                "bleed": ("抽汽 kJ/kg", 2600),
            },
            heater,
            "抽汽 2 kg/s，汇流 22 kg/s",
            "出口高于热端拒绝",
        ),
        Task(
            434,
            "凝汽器端差与表观 UA",
            "按冷却水温升计算热量，以对数平均温差复核传热",
            {
                "flow": ("冷却水 kg/s", 100),
                "cp": ("定压比热 kJ/(kg·K)", 4.18),
                "inlet": ("进口 °C", 20),
                "outlet": ("出口 °C", 30),
                "sat": ("凝结 °C", 40),
            },
            cooler,
            "端差 10 K、热量 4180 kW",
            "出口不低于凝结温度拒绝",
        ),
        Task(
            435,
            "两相蒸汽干度拆解",
            "用同压饱和端点核对汽液量和比焓",
            {
                "flow": ("湿蒸汽 kg/s", 20),
                "liquid": ("饱和液焓 kJ/kg", 500),
                "vapor": ("饱和汽焓 kJ/kg", 2700),
                "actual": ("混合焓 kJ/kg", 2480),
            },
            moisture,
            "汽相 18 kg/s，液相 2 kg/s",
            "比焓超出饱和范围拒绝",
        ),
        Task(
            436,
            "变工况气体体积折算",
            "逐段使用绝压、热力学温度和压缩因子折算表量",
            {
                "reference": ref,
                "readings": (
                    "段、体积 m³、绝压 kPa、温度 °C、压缩因子",
                    [
                        {"id": "A", "volume": 50, "p": 200, "t": 20, "z": 1},
                        {"id": "B", "volume": 25, "p": 180, "t": 20, "z": 0.9},
                    ],
                ),
            },
            gas,
            "两段折算后共 150 m³",
            "参比绝压为零拒绝",
        ),
        Task(
            437,
            "原油含水与沉积物扣量",
            "各批扣除水和沉积物后以各自净油密度换算",
            {
                "lots": (
                    "批号、毛 t、水 %、杂质 %、净油密度 t/m³",
                    [
                        {
                            "name": "A",
                            "mass": 100,
                            "water": 12,
                            "sediment": 3,
                            "density": 0.85,
                        },
                        {
                            "name": "B",
                            "mass": 50,
                            "water": 9,
                            "sediment": 1,
                            "density": 0.9,
                        },
                    ],
                )
            },
            oil,
            "净油 130 t，净体积 150 m³",
            "含水与沉积之和大于 100% 拒绝",
        ),
        Task(
            438,
            "油罐液位分段查容",
            "从罐容表恢复期初期末的区间与收发变动",
            {
                "table": ("液位 mm 和累计容积 m³", [[0, 0], [1000, 30], [2000, 70]]),
                "start": ("期初液位 mm", 500),
                "finish": ("期末液位 mm", 1500),
            },
            tank,
            "净增加 35 m³",
            "表外液位拒绝",
        ),
        Task(
            439,
            "管线参比储量变化",
            "按各段内径、长度和两次气体状态复算管存变化",
            {
                "reference": ref,
                "pipes": (
                    "段、内径 mm、长度 m、初末绝压 kPa、温度 °C、压缩因子",
                    [
                        {
                            "id": "P",
                            "bore": 500,
                            "length": 100,
                            "before": {"p": 300, "t": 20, "z": 1},
                            "after": {"p": 200, "t": 20, "z": 1},
                        }
                    ],
                ),
            },
            linepack,
            "降压后减少一倍几何容积的参比量",
            "状态字段不全拒绝",
        ),
        Task(
            440,
            "多源燃气热值分摊",
            "用同口径的气体体积与低位热值计算混供热量",
            {
                "fuels": (
                    "气源、参比 m³、低位 MJ/m³",
                    [
                        {"name": "甲", "volume": 80, "lhv": 35},
                        {"name": "乙", "volume": 20, "lhv": 40},
                    ],
                )
            },
            fuel,
            "混供热值 36 MJ/m³，热量 1 MWh",
            "无热量贡献拒绝",
        ),
    ]
