"""141–150. Offline energy reporting, equipment explanation and source-linked captions."""

import math
from decimal import Decimal
from xml.sax.saxutils import escape

from .core import Feature, Result
from .industry_common import (
    array,
    check,
    integer,
    number,
    positive,
    rows,
    svg,
    text,
    worksheet,
)


def kwh(v):
    return Decimal(str(number(v, "电量", 0, 1e9)))


def meter(d):
    modulus = kwh(d["modulus"])
    stamps = []
    values = []
    total = Decimal(0)
    for i, r in enumerate(rows(d["readings"], "minute counter wraps", least=2)):
        minute = integer(r["minute"], "相对分钟", 0, 10**7)
        counter = kwh(r["counter"])
        wraps = integer(r["wraps"], "回卷次数", 0, 5)
        check(counter < modulus, "表读数不得达到计数模数")
        if i:
            start, before = stamps[-1]
            check(minute > start, "表读数时间不递增")
            value = counter - before + wraps * modulus
            check(value >= 0, "负差需明确记录回卷，复位不得按回卷处理")
            total += value
            values.append(
                [start, minute, float(value), float(value * 60 / (minute - start))]
            )
        else:
            check(wraps == 0, "起始读数的回卷次数须为零")
        stamps.append((minute, counter))
    return Result(
        f"分段累计 {total:.8g} kWh",
        {"total_kwh": float(total), "intervals": values},
        ["仅接受明确记录的回卷次数，不适用于换表、复位或倒送"],
        {
            "meter.csv": worksheet(
                ["起始分钟", "终止分钟", "电量 kWh", "平均功率 kW"], values
            )
        },
    )


def tariff(d):
    cursor = 0
    cost = Decimal(0)
    energy = Decimal(0)
    values = []
    for r in rows(d["bands"], "name start end price", key="name"):
        a, b = (
            integer(r["start"], "起始小时", 0, 23),
            integer(r["end"], "结束小时", 1, 24),
        )
        check(a == cursor and a < b, "电价区间需从 0 点起连续覆盖一天")
        rate = Decimal(str(number(r["price"], "电价", 0, 100)))
        amount = sum(kwh(q) for q in array(d["hours"], "24 个小时电量", 24, 24)[a:b])
        cost += amount * rate
        energy += amount
        cursor = b
        values.append([r["name"], float(amount), float(rate), float(amount * rate)])
    check(cursor == 24, "价段没有覆盖至当日 24 时")
    return Result(
        f"电能量费用合计 {cost:.2f} 元",
        {
            "intervals": values,
            "total_yuan": float(cost),
            "total_kwh": float(energy),
            "average_price": float(cost / energy) if energy else None,
        },
        ["按输入的固定 24 小时账期估算电能量费用，未计其他费用"],
        {"tariff.csv": worksheet(["价段", "kWh", "元/kWh", "元"], values)},
    )


def transformer(d):
    actual = kwh(d["meter"])
    ratios = []
    for k in ("ct", "pt"):
        a, b = array(d[k], k, 2, 2)
        ratios.append(Decimal(str(positive(a))) / Decimal(str(positive(b))))
    check(type(d["primary"]) is bool, "须声明计量侧")
    corrected = actual if d["primary"] else actual * ratios[0] * ratios[1]
    gap = kwh(d["statement"]) - corrected
    return Result(
        f"一次侧电量 {corrected:.7g} kWh",
        {
            "multiplier": float(ratios[0] * ratios[1]),
            "primary_kwh": float(corrected),
            "discrepancy_kwh": float(gap),
            "scaled": not d["primary"],
        },
        ["仪表已显示一次量，未再次折算"] if d["primary"] else [],
    )


def demand(d):
    step = integer(d["minutes"], "采样间隔", 1, 1440)
    period = integer(d["window"], "窗口时长", step, 1440)
    check(period % step == 0, "窗口必须包含整数个采样间隔")
    n = period // step
    samples = [kwh(v) for v in array(d["energy"], "等时段电量", n, 1440)]
    subtotal = sum(samples[:n])
    values = [subtotal]
    for i in range(n, len(samples)):
        subtotal += samples[i] - samples[i - n]
        values.append(subtotal)
    peak = max(values)
    starts = [i * step for i, q in enumerate(values) if q == peak]
    return Result(
        f"滚动峰值 {peak * 60 / period:.7g} kW，共 {len(starts)} 个并列窗口",
        {
            "peak_kw": float(peak * 60 / period),
            "window_starts_min": starts,
            "window_min": period,
            "windows_kw": [float(q * 60 / period) for q in values],
        },
    )


def triangle(d):
    u = positive(d["voltage"], "线电压")
    i = positive(d["current"], "线电流")
    p = number(d["power"], "有功功率", 0)
    check(d["kind"] in ("lag", "lead"), "须注明超前 lead 或滞后 lag")
    s = math.sqrt(3) * u * i / 1000
    check(p <= s, "有功功率超过视在功率，请检查计量侧与单位")
    q = math.sqrt((s - p) * (s + p)) * (1 if d["kind"] == "lag" else -1)
    x, y = 48 + 255 * p / s, 290 - 255 * q / s
    body = f'<rect width="640" height="575" fill="#edf6ff"/><path d="M48 290 H{x} V{y} Z" fill="#d9f3ed" stroke="#146282" stroke-width="3"/>'
    for j, title in enumerate(
        [f"P   {p:.6g} kW", f"Q   {q:.6g} kvar", f"S   {s:.6g} kVA", f"PF  {p / s:.6g}"]
    ):
        body += f'<text x="355" y="{218 + 44 * j}" font-size="20">{title}</text>'
    return Result(
        f"三相功率因数 {p / s:.5g}",
        {"kva": s, "kvar": q, "pf": p / s},
        ["仅适用于平衡三相正弦稳态负载，滞后记正"],
        {"triangle.svg": svg("0 0 640 575", body)},
    )


def pump(d):
    q, h, p, speed = [positive(d[k]) for k in ("flow", "head", "shaft", "speed")]
    results = []
    for x in array(d["targets"], "目标转速", 1, 60):
        rpm = positive(x, "模拟转速")
        r = rpm / speed
        results.append([rpm, q * r, h * r * r, p * r**3])
    return Result(
        f"{len(results)} 组相似工况演示",
        {"reference_rpm": speed, "estimates": results},
        ["同叶轮、相似工况和近似等效率假设，不能推断实际管网工作点或可用转速"],
        {
            "similarity.csv": worksheet(
                ["r/min", "流量 m³/h", "扬程 m", "轴功率 kW"], results
            )
        },
    )


def exchanger(d):
    def power(v, dir_):
        r = rows([v], "kg_s cp inlet outlet")[0]
        dt = (
            number(r["inlet"], "入口温度", -273.15, 5000)
            - number(r["outlet"], "出口温度", -273.15, 5000)
        ) * dir_
        check(dt > 0, "需热侧降温且冷侧升温")
        return dt * positive(r["kg_s"], "质量流量") * positive(r["cp"], "比热")

    a = power(d["hot"], 1)
    b = power(d["cold"], -1)
    diff = a - b
    threshold = number(d["tolerance"], "热量差上限 kW", 0)
    return Result(
        f"冷热侧热量差 {diff:.5g} kW",
        {"released_kw": a, "absorbed_kw": b, "residual_kw": diff},
        ["按稳态、无相变和定比热计算"]
        + (["两侧热量差超过限值"] if abs(diff) > threshold + 1e-9 else []),
    )


def thermal(d):
    gross = positive(d["gross"], "发电量 MWh")
    aux = number(d["aux"], "厂用电量 MWh", 0, gross)
    fuel = positive(d["fuel"], "耗料量 t")
    lhv = positive(d["lhv"], "低位热值 MJ/kg")
    q = fuel * lhv
    net = gross - aux
    check(net > 0 and gross * 3.6 <= q, "净电量须为正，发电能量不能超过输入热量")
    return Result(
        f"净电效率约 {net * 360 / q:.5g}%",
        {
            "heat_gj": q,
            "gross_efficiency_pct": gross * 360 / q,
            "net_efficiency_pct": net * 360 / q,
            "net_rate_kj_kwh": 1000 * q / net,
            "net_mwh": net,
            "aux_pct": 100 * aux / gross,
        },
        ["假定同一时段单一热源发电且无供热分摊"],
    )


def downtime(d):
    duration = integer(d["period"], "统计分钟", 1, 10**7)
    base = positive(d["reference"], "参照功率 kW")
    merged = []
    periods = []
    for r in rows(d["events"], "id start end", key="id"):
        a, b = [integer(r[k], "起止分钟", 0, duration) for k in ("start", "end")]
        check(a < b, "停机终点须晚于起点")
        periods.append((a, b))
    for a, b in sorted(periods):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    down = sum(b - a for a, b in merged)
    return Result(
        f"合并停机 {down} 分钟",
        {
            "intervals": merged,
            "down_min": down,
            "uptime_pct": 100 * (duration - down) / duration,
            "reference_kwh": base * down / 60,
        },
        ["同一设备完全停机，基准功率折算仅作对照，未核实际损失"],
    )


def stamp(k):
    s, ms = divmod(k, 1000)
    minutes, s = divmod(s, 60)
    h, m = divmod(minutes, 60)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def captions(d):
    fps = integer(d["fps"], "帧率", 1, 120)
    facts = {}
    for r in rows(d["facts"], "id name unit value source", key="id"):
        name = text(r["name"], limit=28)
        unit = text(r["unit"], limit=12)
        check("-->" not in name + unit, "名称或单位不能包含字幕时间分隔符")
        val = number(r["value"], "读数")
        facts[r["id"]] = (name, unit, val, text(r["source"]))
    cues = ["WEBVTT", ""]
    trace = []
    prev = 0
    for r in rows(d["shots"], "id start end fact", key="id"):
        a, b = [integer(r[k], "帧号", 0, 24 * 3600 * fps) for k in ("start", "end")]
        check(prev <= a < b, "镜头区间须按时间排列且互不重叠")
        fact = text(r["fact"])
        check(fact in facts, "数字未关联事实表")
        name, unit, val, source = facts[fact]
        label = f"{name}为 {val} {unit}。"
        cues.extend(
            [
                f"{stamp(round(a * 1000 / fps))} --> {stamp(round(b * 1000 / fps))}",
                escape(label),
                "",
            ]
        )
        trace.append([r["id"], a, b, fact, label, source])
        prev = b
    return Result(
        f"由 {len(facts)} 条指标记录生成 {len(trace)} 个字幕区间",
        {"used_facts": sorted({x[3] for x in trace}), "frames": prev},
        ["文字直接引用输入值，出处和计量口径仍需独立复核"],
        {
            "metrics.vtt": ("\n".join(cues) + "\n").encode(),
            "trace.csv": worksheet(
                ["镜头", "起始帧", "截止帧不含", "指标", "字幕", "来源"], trace
            ),
        },
    )


def features():
    return [
        Feature(
            141,
            "累计电表跨周回读",
            "按仪表逐段记录的回卷次数还原分段电量与平均功率",
            {
                "modulus": ("计数模数 kWh", 10000),
                "readings": (
                    "相对分钟、累计电量与本区间回卷次数",
                    [
                        {"minute": 0, "counter": 9990, "wraps": 0},
                        {"minute": 15, "counter": 5, "wraps": 1},
                    ],
                ),
            },
            meter,
            "样例还原 15 kWh 与 60 kW",
            "负差未注明回卷时拒绝",
        ),
        Feature(
            142,
            "分时电量计价",
            "按连续整点价段汇总各时段电量与电能量费用",
            {
                "hours": ("逐小时 kWh", [20] * 8 + [50] * 8 + [30] * 8),
                "bands": (
                    "时段、起止小时与元/kWh",
                    [
                        {"name": "谷", "start": 0, "end": 8, "price": 0.4},
                        {"name": "平", "start": 8, "end": 16, "price": 0.7},
                        {"name": "峰", "start": 16, "end": 24, "price": 1.0},
                    ],
                ),
            },
            tariff,
            "全天 800 kWh，电能量费 584 元",
            "价段重叠或不足 24 小时拒绝",
        ),
        Feature(
            143,
            "计量倍率复核",
            "区分一次侧显示与二次侧表底，按 CT、PT 铭牌比对账单",
            {
                "meter": ("表计电量 kWh", 50),
                "ct": ("电流互感比 [一次,二次]", [200, 5]),
                "pt": ("电压互感比 [一次,二次]", [10000, 100]),
                "primary": ("已显示一次量", False),
                "statement": ("账单 kWh", 200000),
            },
            transformer,
            "二次量只乘一次倍率，保留账单减测算差额",
            "零变比或非布尔计量侧拒绝",
        ),
        Feature(
            144,
            "滚动需量峰值",
            "对等间隔电量滑动求和，保留所有并列窗口",
            {
                "minutes": ("采样间隔 min", 5),
                "window": ("需量窗口 min", 15),
                "energy": ("分段电量 kWh", [2, 4, 6, 5, 2, 1]),
            },
            demand,
            "首个峰值窗口在第 5 分钟，对应 60 kW",
            "缺少完整窗口或时间步不整除时拒绝",
        ),
        Feature(
            145,
            "三相功率三角形",
            "从线电压、线电流与有功功率绘制有符号无功分量",
            {
                "voltage": ("线电压 V", 400),
                "current": ("线电流 A", 100),
                "power": ("有功 kW", 60),
                "kind": ("滞后 lag 或超前 lead", "lag"),
            },
            triangle,
            "有功与无功平方和等于视在功率平方，导出 SVG",
            "有功超过视在功率时拒绝",
        ),
        Feature(
            146,
            "离心泵相似工况对比",
            "按转速比一次、二次和三次关系演示流量、扬程与轴功率",
            {
                "flow": ("基准流量 m³/h", 100),
                "head": ("基准扬程 m", 32),
                "shaft": ("基准轴功率 kW", 20),
                "speed": ("基准转速 r/min", 1500),
                "targets": ("演示转速 r/min", [750, 1200, 1500]),
            },
            pump,
            "半速示例为 50 m³/h、8 m、2.5 kW",
            "零基准转速拒绝",
        ),
        Feature(
            147,
            "换热器两侧能量差",
            "核对冷热侧质量流量、比热与进出口温度",
            {
                "hot": (
                    "热侧 kg/s、kJ/(kg·K)、进出 ℃",
                    {"kg_s": 10, "cp": 4.2, "inlet": 80, "outlet": 60},
                ),
                "cold": (
                    "冷侧同单位",
                    {"kg_s": 20, "cp": 4.2, "inlet": 25, "outlet": 35},
                ),
                "tolerance": ("两侧残差限值 kW", 0.1),
            },
            exchanger,
            "样例两侧各为 840 kW，残差为零",
            "热侧升温或冷侧降温时拒绝",
        ),
        Feature(
            148,
            "发电与供电热耗对照",
            "按低位热值计算燃料输入，分列毛净电效率与净热耗",
            {
                "gross": ("发电量 MWh", 100),
                "aux": ("厂用电量 MWh", 5),
                "fuel": ("燃料量 t", 50),
                "lhv": ("低位热值 MJ/kg", 20),
            },
            thermal,
            "样例毛效率 36%，净效率 34.2%",
            "净电量非正或输入热量不足拒绝",
        ),
        Feature(
            149,
            "停机事件并集合并",
            "消除同一设备重复告警造成的停时与基准电量重复计算",
            {
                "period": ("统计分钟", 1440),
                "reference": ("基准功率 kW", 600),
                "events": (
                    "相对分钟起止",
                    [
                        {"id": "A", "start": 30, "end": 70},
                        {"id": "B", "start": 60, "end": 90},
                    ],
                ),
            },
            downtime,
            "合并停机 60 分钟，基准电量 600 kWh",
            "负时长或跨统计边界拒绝",
        ),
        Feature(
            150,
            "指标到讲解字幕",
            "从有出处的事实表生成逐镜 WebVTT 与可逐行追溯的原值清单",
            {
                "fps": ("整数帧率", 24),
                "facts": (
                    "指标名、单位、读数和出处",
                    [
                        {
                            "id": "M",
                            "name": "净发电量",
                            "unit": "MWh",
                            "value": 95,
                            "source": "示例日报 A3",
                        }
                    ],
                ),
                "shots": (
                    "镜头、半开帧区间和指标编号",
                    [{"id": "S1", "start": 0, "end": 96, "fact": "M"}],
                ),
            },
            captions,
            "示例 96 帧生成 4 秒字幕，出处只入追溯表",
            "无出处、未知指标或重叠镜头拒绝",
        ),
    ]
