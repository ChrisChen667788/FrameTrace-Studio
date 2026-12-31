"""131–140. Mass-rate worksheets for explaining mineral processing data."""

import itertools
from decimal import Decimal
from math import exp, log
from xml.sax.saxutils import escape

from .core import Feature, Result
from .industry_common import check, graph, number, positive, rows, svg, text, worksheet


def mass(q):
    return Decimal(str(number(q, "质量或流量", 0, 1e7)))


def fraction(q):
    return Decimal(str(number(q, "百分数", 0, 100))) / 100


def wet(d):
    lots = []
    dry = water = Decimal(0)
    for r in rows(d["lots"], "lot wet moisture", key="lot"):
        m = mass(r["wet"])
        h = fraction(r["moisture"])
        check(m > 0 and h < 1, "湿矿须含干固体")
        dry += m * (1 - h)
        water += m * h
        lots.append([r["lot"], float(m * (1 - h)), float(m * h)])
    return Result(
        f"折干量 {dry:.5f} t",
        {
            "dry_t": float(dry),
            "water_t": float(water),
            "blended_moisture_pct": float(100 * water / (dry + water)),
        },
        files={"ore.csv": worksheet(["批次", "干固体 t", "水 t"], lots)},
    )


def density(d):
    q = positive(d["volume"], "浆体流量")
    slurry, solid, liquid = [
        positive(d[k], "密度", 1e5) for k in ("slurry", "solid", "liquid")
    ]
    check(liquid < slurry < solid, "实测浆体密度须在液体和高密度固体之间")
    vf = (slurry - liquid) / (solid - liquid)
    f = solid * vf / slurry
    return Result(
        f"反演固体质量分数 {100 * f:.5g}%",
        {
            "solid_volume_pct": 100 * vf,
            "solid_mass_pct": 100 * f,
            "dry_kg_h": q * vf * solid,
            "liquid_kg_h": q * (1 - vf) * liquid,
        },
        ["按体积可加、无气泡的两相混合计算"],
    )


def recovery(d):
    raw = mass(d["feed"])
    f, c, t = [fraction(d[k]) for k in ("feed_grade", "concentrate", "tail")]
    check(raw > 0 and c > f > t, "应满足精矿品位 > 给矿品位 > 尾矿品位且有正给矿量")
    yield_fraction = (f - t) / (c - t)
    recovered = yield_fraction * c / f
    return Result(
        f"精矿产率 {yield_fraction * 100:.4f}%，目标组分回收率 {recovered * 100:.4f}%",
        {
            "concentrate_t_h": float(raw * yield_fraction),
            "tail_t_h": float(raw * (1 - yield_fraction)),
            "yield_pct": float(100 * yield_fraction),
            "recovery_pct": float(100 * recovered),
            "recovered_t_h": float(raw * yield_fraction * c),
            "loss_t_h": float(raw * (1 - yield_fraction) * t),
        },
        ["两产品、稳态、同干基同组分假设。计算产量不能代替实测量。"],
    )


def assay(d):
    tolerance = mass(d["limit"])
    sides = set()
    sums = {k: Decimal(0) for k in ("wet", "solid", "liquid", "target", "gangue")}
    details = []
    for r in rows(d["streams"], "id direction slurry solids grade", least=2, key="id"):
        side = text(r["direction"])
        check(side in ("in", "out"), "方向限 in 或 out")
        sides.add(side)
        m = mass(r["slurry"])
        check(m > 0, "流股须大于零")
        s = m * fraction(r["solids"])
        t = s * fraction(r["grade"])
        check(s > 0 or r["grade"] == 0, "纯水流不能标干基品位")
        components = {
            "wet": m,
            "solid": s,
            "liquid": m - s,
            "target": t,
            "gangue": s - t,
        }
        for name, v in components.items():
            sums[name] += v if side == "in" else -v
        details.append(
            dict(
                id=r["id"],
                direction=side,
                **{k: float(v) for k, v in components.items()},
            )
        )
    check(len(sides) == 2, "同一边界必须包含进料与出料")
    errors = [k for k, v in sums.items() if abs(v) > tolerance]
    return Result(
        f"物料衡算 · {len(errors)} 个量超差",
        {
            "residual_t_h": {k: float(v) for k, v in sums.items()},
            "streams": details,
            "failed": errors,
        },
        ["同边界同时段稳态，目标组分按干基计。残差为入减出。"]
        + ["超差项 " + k for k in errors],
    )


def circuit(d):
    f = mass(d["fresh"])
    r = fraction(d["return_pct"])
    check(f > 0 and r < 1, "新料必须为正且返料比例小于 100%")
    gross = f / (1 - r)
    returned = gross * r
    measured = mass(d["reported"])
    gap = measured - returned
    tolerance = mass(d["tolerance"])
    return Result(
        f"循环负荷 {100 * returned / f:.4g}%",
        {
            "gross_t_h": float(gross),
            "returned_t_h": float(returned),
            "product_t_h": float(f),
            "circulating_pct": float(100 * returned / f),
            "return_error_t_h": float(gap),
        },
        ["实测返料偏离稳态反算"] if abs(gap) > tolerance else [],
    )


def sieve(d):
    points = rows(d["passing"], "micron pct", least=2)
    values = [
        (positive(r["micron"], "筛孔"), number(r["pct"], "通过率", 0, 100))
        for r in points
    ]
    check(
        all(a < c and b <= e for (a, b), (c, e) in itertools.pairwise(values)),
        "筛孔必须递增，累计通过率不得倒退",
    )
    target = number(d["target"], "目标通过率", 0.01, 99.99)
    check(values[0][1] <= target <= values[-1][1], "目标在采样范围之外，不外推")
    at = [m for m, f in values if f == target]
    check(len(at) < 2, "目标恰在平台，粒径不唯一")
    if at:
        size = at[0]
    else:
        (a, b), (x, y) = next(
            q for q in itertools.pairwise(values) if q[0][1] < target < q[1][1]
        )
        size = exp(log(a) + (target - b) / (y - b) * log(x / a))
    return Result(
        f"P{target:g} 约 {size:.5g} μm",
        {"micron": size, "target_pct": target, "measured": bool(at)},
        [] if at else ["粒径采用对数插值，结果为估算"],
    )


def dilution(d):
    feeds = rows(d["feeds"], "id total pct", key="id")
    total = solid = Decimal(0)
    for r in feeds:
        m = mass(r["total"])
        check(m > 0, "给料不得为零")
        total += m
        solid += m * fraction(r["pct"])
    t = fraction(d["target"])
    check(solid > 0 and t > 0, "固体流量及目标浓度须为正")
    amount = solid / t - total
    outcome = "需移出液体" if amount < 0 else "需补加水"
    return Result(
        f"{outcome} {abs(amount):.5g} t/h",
        {
            "water_delta_t_h": float(amount),
            "blended_pct": float(100 * solid / total),
            "target_slurry_t_h": float(solid / t),
        },
        ["仅补水不能达到更高浓度"] if amount < 0 else [],
    )


def inventory(d):
    times = rows(d["rates"], "seconds inlet outlet", least=2)
    opening = mass(d["start_kg"])
    measured = mass(d["end_kg"])
    predicted = opening
    series = []
    for i, r in enumerate(times):
        t = mass(r["seconds"])
        flux = mass(r["inlet"]) - mass(r["outlet"])
        if i:
            prev_t, prev_flux, prev = series[-1]
            dt = t - prev_t
            check(dt > 0, "采样时间须严格增加")
            if prev_flux < 0 < flux:
                check(
                    prev - dt * prev_flux**2 / (2 * (flux - prev_flux)) >= 0,
                    "采样点间推算库存为负",
                )
            predicted += (prev_flux + flux) * dt / 2
            check(predicted >= 0, "采样点推算库存为负")
        series.append((t, flux, predicted))
    delta = predicted - measured
    return Result(
        f"末库存差 {delta:.6g} kg",
        {
            "predicted_kg": float(predicted),
            "residual_kg": float(delta),
            "trajectory": [[float(x) for x in r] for r in series],
        },
        ["按相邻流率线性变化积分，库存变化不能解释为稳态损失"],
    )


def stock(d):
    batches = []
    for r in rows(d["stock"], "lot dry grade", key="lot"):
        qty = mass(r["dry"])
        check(qty > 0, "批次库存须为正")
        batches.append([r["lot"], qty, fraction(r["grade"])])
    requested = mass(d["take"])
    check(0 < requested <= sum(r[1] for r in batches), "提取量必须为正且不超过库存")
    remaining = requested
    mineral = Decimal(0)
    ledger = []
    for lot, qty, grade in batches:
        use = min(qty, remaining)
        remaining -= use
        mineral += use * grade
        ledger.append({"lot": lot, "used_t": float(use), "left_t": float(qty - use)})
    return Result(
        f"本批合并干基品位 {100 * mineral / requested:.6g}%",
        {
            "grade_pct": float(100 * mineral / requested),
            "contained_t": float(mineral),
            "ledger": ledger,
        },
        ["按清单顺序先进先出，未回写批次库存"],
    )


def flowsheet(d):
    totals = {}
    parents = {}
    paths = []
    for r in rows(d["lines"], "id start end dry", most=24, key="id"):
        a, b = text(r["start"], limit=10), text(r["end"], limit=10)
        rate = mass(r["dry"])
        check(rate > 0, "干基流率须为正")
        parents.setdefault(a, set())
        parents.setdefault(b, set()).add(a)
        totals.setdefault(a, [Decimal(0), Decimal(0)])[1] += rate
        totals.setdefault(b, [Decimal(0), Decimal(0)])[0] += rate
        paths.append((a, b, rate))
    order = graph(parents, parents)
    limit = mass(d["tolerance"])
    errors = {
        k: float(a - b)
        for k, (a, b) in totals.items()
        if a and b and abs(a - b) > limit
    }
    check(not errors, "内部节点干基收支不符：" + "、".join(errors))
    # One row per flow avoids crossing paths even with parallel branches.
    paths.sort(key=lambda line: (order.index(line[0]), order.index(line[1])))
    body = '<rect width="100%" height="100%" fill="#f4f8fb"/><text x="28" y="32" font-size="17">干矿物流　t/h</text>'
    for i, (a, b, rate) in enumerate(paths):
        y = 70 + i * 55
        body += f'<g transform="translate(28,{y})"><text>{escape(a)}</text><path stroke="#347699" stroke-width="2" d="M190 -7 H433"/><path fill="#347699" d="M440 -7 l-12 -6 v12Z"/><text x="312" y="-14" text-anchor="middle">{rate:.7g}</text><text x="458">{escape(b)}</text></g>'
    return Result(
        f"{len(paths)} 条干基流程关系",
        {
            "sequence": order,
            "in_out_t_h": {k: [float(x) for x in v] for k, v in totals.items()},
        },
        ["仅核对直通流程内部节点，循环负荷需另行求解"],
        {"flowsheet.svg": svg(f"0 0 710 {70 + 55 * len(paths)}", body)},
    )


def features():
    return [
        Feature(
            131,
            "湿矿批次折干",
            "逐批分离干固体和水量，以湿重加权合并水分",
            {
                "lots": (
                    "湿重 t 与湿基含水率 %",
                    [
                        {"lot": "A", "wet": 80, "moisture": 10},
                        {"lot": "B", "wet": 20, "moisture": 25},
                    ],
                )
            },
            wet,
            "样例折干 87 t，水 13 t，导出逐批表",
            "全水批次或重复批号拒绝",
        ),
        Feature(
            132,
            "体积流量转两相质量流",
            "由三种密度反演体积浓度和质量浓度",
            {
                "volume": ("浆体流量 m³/h", 100),
                "slurry": ("浆体密度 kg/m³", 1450),
                "solid": ("固体密度 kg/m³", 2800),
                "liquid": ("液体密度 kg/m³", 1000),
            },
            density,
            "样例固体 70,000 kg/h，液体 75,000 kg/h",
            "浆体密度不在两相密度之间时拒绝",
        ),
        Feature(
            133,
            "萤石两产品品位反算",
            "根据同一 CaF₂ 干基化验反算精矿产率、回收率和尾矿损失",
            {
                "feed": ("干给矿 t/h", 100),
                "feed_grade": ("原矿品位 %", 40),
                "concentrate": ("精矿品位 %", 94),
                "tail": ("尾矿品位 %", 4),
            },
            recovery,
            "样例精矿 40 t/h，CaF₂ 回收率 94%",
            "混淆精尾矿品位时拒绝",
        ),
        Feature(
            134,
            "多流股固液与组分闭合",
            "逐流分解干固体、水、目标组分与脉石，联合复算残差",
            {
                "streams": (
                    "进出、矿浆 t/h、固体质量 %、干基品位 %",
                    [
                        {
                            "id": "给矿",
                            "direction": "in",
                            "slurry": 100,
                            "solids": 40,
                            "grade": 40,
                        },
                        {
                            "id": "精矿",
                            "direction": "out",
                            "slurry": 20,
                            "solids": 80,
                            "grade": 94,
                        },
                        {
                            "id": "尾矿",
                            "direction": "out",
                            "slurry": 80,
                            "solids": 30,
                            "grade": 4,
                        },
                    ],
                ),
                "limit": ("各项残差限值 t/h", 0.001),
            },
            assay,
            "示例五项残差为零，即使总重闭合仍检查组分",
            "纯水标有非零干基品位时拒绝",
        ),
        Feature(
            135,
            "返料循环负荷核算",
            "区分返料占总入料的比例与循环负荷，复核返料仪表",
            {
                "fresh": ("新给料 t/h", 100),
                "return_pct": ("返料占总入料 %", 60),
                "reported": ("实测返料 t/h", 150),
                "tolerance": ("偏差限值 t/h", 1),
            },
            circuit,
            "样例返料 150 t/h，总入料 250 t/h",
            "返料比例达到 100% 时拒绝",
        ),
        Feature(
            136,
            "筛析曲线目标粒径",
            "按累计通过率定位粒径区间并作对数插值",
            {
                "passing": (
                    "筛孔 μm 与通过率 %",
                    [{"micron": 50, "pct": 60}, {"micron": 200, "pct": 100}],
                ),
                "target": ("目标累计通过率 %", 80),
            },
            sieve,
            "样例 P80 为 100 μm，注明是否实测",
            "不外推，目标位于平台时拒绝",
        ),
        Feature(
            137,
            "分流混浆补水量",
            "保留混合后的干固体，求目标浓度对应的液体增减",
            {
                "feeds": (
                    "各流股 t/h 与固体质量 %",
                    [
                        {"id": "A", "total": 50, "pct": 60},
                        {"id": "B", "total": 50, "pct": 40},
                    ],
                ),
                "target": ("目标浓度 %", 40),
            },
            dilution,
            "样例需补水 25 t/h，需脱水时另作提示",
            "目标浓度为零时拒绝",
        ),
        Feature(
            138,
            "非稳态库存复算",
            "将不等间隔进出流率按梯形积分，比较期末库存",
            {
                "rates": (
                    "时刻 s、进流与出流 kg/s",
                    [
                        {"seconds": 0, "inlet": 10, "outlet": 8},
                        {"seconds": 30, "inlet": 12, "outlet": 8},
                        {"seconds": 50, "inlet": 8, "outlet": 8},
                    ],
                ),
                "start_kg": ("期初库存 kg", 500),
                "end_kg": ("期末实测 kg", 630),
            },
            inventory,
            "样例库存增长 130 kg，检查区间内负库存",
            "重复采样时间拒绝",
        ),
        Feature(
            139,
            "堆场先进先出配矿",
            "按干重消耗批次，给出混合品位和逐批剩余",
            {
                "stock": (
                    "批次、干重 t 和品位 %",
                    [
                        {"lot": "A", "dry": 60, "grade": 30},
                        {"lot": "B", "dry": 90, "grade": 50},
                    ],
                ),
                "take": ("本次提取 t", 100),
            },
            stock,
            "提取后混合品位 38%，B 批剩余 50 t",
            "超库存提取拒绝",
        ),
        Feature(
            140,
            "干矿物流讲解图",
            "核算直通节点后生成可编辑的流向箭头和流率标注",
            {
                "lines": (
                    "起点、终点与干基流率 t/h",
                    [
                        {"id": "F", "start": "给料", "end": "分选", "dry": 100},
                        {"id": "C", "start": "分选", "end": "精矿", "dry": 40},
                        {"id": "T", "start": "分选", "end": "尾矿", "dry": 60},
                    ],
                ),
                "tolerance": ("内部节点残差上限 t/h", 0.01),
            },
            flowsheet,
            "按上游到下游给出节点次序并导出 SVG",
            "环路或超差内部节点拒绝",
        ),
    ]
