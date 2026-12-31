"""201–210 · Source-aligned numbers and chart preflight."""

import re
from decimal import ROUND_HALF_UP, Decimal

from .core import Feature
from .delivery_common import (
    code,
    day,
    digest,
    integer,
    need,
    number,
    result,
    rounded,
    rows,
    seq,
    sheet,
    text,
)


def anchors(d):
    pages = {r["id"]: text(r["body"], 8000) for r in rows(d["pages"], "id body", "id")}
    found = []
    for item in rows(d["claims"], "id page quote value unit", "id"):
        page = pages.get(code(item["page"]))
        q = text(item["quote"], 500)
        need(
            page and q in page and page.find(q) == page.rfind(q),
            "引文缺失或不唯一，请加上下文",
        )
        start = page.index(q)
        unit = text(item["unit"], 20)
        need(not unit[0].isnumeric(), "单位不能以数字开头")
        # Match against the full source so a cropped quotation such as
        # "8 kWh" inside "128 kWh" cannot turn into an independent reading.
        pattern = (
            r"(?<![\d.,+\-−])(?<![\d.][eE])([+-]?\d+(?:\.\d+)?)\s*"
            + re.escape(unit)
            # A quotation ending before the denominator or exponent of a
            # compound unit cannot be used as evidence for its numerator.
            + r"(?![a-zA-Z0-9%％‰μµΩ°℃⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]"
            + r"|[^\S\n]*[/／⁄∕·⋅×÷*^]"
            + r"|[^\S\n]+(?:m|s|h|kg|N|Pa|K|W|A|mol)(?![a-zA-Z])"
            + r"|[^\S\n]+[a-zA-ZμµΩ]+[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹^])"
        )
        matches = [
            m
            for m in re.finditer(pattern, page)
            if m.start() >= start and m.end() <= start + len(q)
        ]
        need(
            len(matches) == 1 and Decimal(matches[0][1]) == number(item["value"]),
            "该单位数值不唯一，或与引文不符",
        )
        found.append(
            {
                "id": item["id"],
                "page": item["page"],
                "start": start,
                "end": start + len(q),
                "source_sha256": digest(page.encode()),
                "unit": unit,
                "value": item["value"],
            }
        )
    return result(
        f"已定位 {len(found)} 处指标引文",
        {"anchors": found},
        "anchors",
        ["仅核对文字与位置，原始材料的真实性和数值语义需人工复核。"],
    )


UNITS = {
    "Wh": ("energy", "1"),
    "kWh": ("energy", "1000"),
    "MWh": ("energy", "1000000"),
    "GWh": ("energy", "1000000000"),
    "W": ("power", "1"),
    "kW": ("power", "1000"),
    "MW": ("power", "1000000"),
    "g": ("mass", "1"),
    "kg": ("mass", "1000"),
    "t": ("mass", "1000000"),
    "s": ("time", "1"),
    "ms": ("time", ".001"),
    "min": ("time", "60"),
    "h": ("time", "3600"),
}


def units(d):
    dest = text(d["target"])
    need(dest in UNITS, "不支持的目标单位")
    dim, scale = UNITS[dest]
    values = []
    for row in rows(d["readings"], "id value unit", "id"):
        unit = text(row["unit"])
        need(unit in UNITS and UNITS[unit][0] == dim, "不同量纲不能合并")
        value = number(row["value"]) * Decimal(UNITS[unit][1]) / Decimal(scale)
        need(
            abs(value) <= 2**53 - 1
            and (not value or abs(value) >= Decimal("0.000001")),
            "转换超出显示精度，请更换目标单位",
        )
        values.append([row["id"], rounded(value, 6)])
    return result(
        f"已统一到 {dest}",
        {"unit": dest, "series": values},
        "units",
        files={"readings.csv": sheet(["id", dest], values)},
    )


def weighted(d):
    total = accepted = 0
    details = []
    for r in rows(d["groups"], "id hits trials", "id"):
        tries = integer(r["trials"], 1)
        hits = integer(r["hits"], 0, tries)
        total += tries
        accepted += hits
        details.append([r["id"], rounded(Decimal(hits) * 100 / tries)])
    pooled = rounded(Decimal(accepted) * 100 / total)
    return result(
        f"合并比率 {pooled}%，样本量 {total}",
        {"percent": pooled, "hits": accepted, "trials": total, "groups": details},
        "weighted",
    )


def rates(d):
    first = number(d["baseline"], 0, 100)
    end = number(d["current"], 0, 100)
    relative = rounded((end - first) * 100 / first) if first else None
    return result(
        f"变化 {rounded(end - first):+g} 个百分点",
        {"points": rounded(end - first), "relative_percent": relative},
        "point-change",
        [] if first else ["基期为零，不能计算相对增幅。"],
    )


def percentiles(d):
    sample = sorted(number(x, 0) for x in seq(d["latency"], 1, 10000))
    p = {
        f"p{n}": rounded(sample[(len(sample) * n + 99) // 100 - 1])
        for n in [50, 90, 95, 99, 100]
    }
    target = number(d["limit"], 0)
    slow = sum(x > target for x in sample)
    return result(
        f"P95 为 {p['p95']} ms，超限 {slow} 次",
        {
            "ranks": p,
            "count": len(sample),
            "slow": slow,
            "method": "nearest-rank",
            "slow_percent": rounded(Decimal(slow) * 100 / len(sample)),
        },
        "latency",
        ["样本不足 100 个，P99 对单次变化敏感。"] if len(sample) < 100 else [],
    )


def increments(d):
    prior = None
    changes = []
    previous_date = None
    for row in rows(d["readings"], "date total reset_base", minimum=2):
        date = day(row["date"])
        value = number(row["total"], 0)
        base = row["reset_base"]
        if prior is None:
            need(base is None, "第一条仅作起点")
        else:
            need(date > previous_date, "日期重复或倒序")
            start = prior if base is None else number(base, 0)
            need(value >= start, "累计值回落，需要明确清零基数")
            changes.append(
                {
                    "end": str(date),
                    "days": (date - previous_date).days,
                    "change": rounded(value - start, 6),
                    "reset": base is not None,
                }
            )
        previous_date, prior = date, value
    return result(
        f"已计算 {len(changes)} 段增量",
        {"deltas": changes},
        "meter-delta",
        ["重置点仅计算重置后的读数，不推断重置前未记录的消耗。"]
        if any(x["reset"] for x in changes)
        else [],
    )


def bridge(d):
    cursor = number(d["opening"])
    end = number(d["closing"])
    bars = []
    for r in rows(d["drivers"], "id delta", "id"):
        stop = cursor + number(r["delta"])
        bars.append((r["id"], rounded(cursor), rounded(stop), r["delta"]))
        cursor = stop
    residual = end - cursor
    return result(
        "改变量已闭合" if not residual else "仍有未解释差额",
        {"bars": bars, "residual": rounded(residual, 8), "balanced": not residual},
        "bridge",
        ["不能把剩余差额分摊至已有因素。"] if residual else [],
        {"bridge.csv": sheet(["driver", "start", "end", "delta"], bars)},
    )


def ranks(d):
    periods = rows(d["periods"], "date values", minimum=2, maximum=100)
    last = {}
    output = []
    prev = None
    for row in periods:
        current = day(row["date"])
        need(prev is None or prev < current, "时期必须递增")
        pairs = {
            r["id"]: number(r["value"])
            for r in rows(row["values"], "id value", "id", maximum=100)
        }
        need(not last or last.keys() == pairs.keys(), "跨期比较成员应一致")
        ordered = sorted(pairs, key=lambda k: (-pairs[k], last.get(k, 0), k))
        place = {}
        for i, k in enumerate(ordered):
            position = (
                i + 1
                if not i or pairs[k] != pairs[ordered[i - 1]]
                else place[ordered[i - 1]]
            )
            place[k] = position
            output.append(
                [str(current), k, position, last[k] - position if k in last else 0]
            )
        last, prev = place, current
    return result(
        f"{len(last)} 个对象，{len(periods)} 期名次",
        {"rows": len(output), "final": last},
        "ranking",
        files={"rank-track.csv": sheet(["date", "id", "rank", "change"], output)},
    )


def simplify(d):
    pts = seq(d["values"], 3, 10000)
    values = [number(x) for x in pts]
    budget = integer(d["points"], 4, 1000)
    groups = (budget - 2) // 2
    indices = {0, len(pts) - 1}
    for i in range(groups):
        part = range(
            1 + (len(pts) - 2) * i // groups, 1 + (len(pts) - 2) * (i + 1) // groups
        )
        if part:
            indices.update(
                [min(part, key=values.__getitem__), max(part, key=values.__getitem__)]
            )
    if len(pts) <= budget:
        indices = set(range(len(pts)))
    trace = [[i, pts[i]] for i in sorted(indices)]
    return result(
        f"{len(pts)} 点压缩为 {len(trace)} 点，保留极值",
        {"trace": trace, "buckets": groups},
        "extrema",
        files={"chart.csv": sheet(["index", "value"], trace)},
    )


def narration(d):
    body = text(d["script"], 12000)
    values = {
        r["id"]: r for r in rows(d["metrics"], "id value decimals unit source", "id")
    }
    cues = []

    def sub(match):
        key = match.group(1)
        need(key in values, "旁白引用了未知指标")
        r = values[key]
        v = number(r["value"])
        places = integer(r["decimals"], 0, 6)
        decimal = v.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        display = f"{decimal:.{places}f}" + text(r["unit"], 16)
        cues.append({"key": key, "source": code(r["source"]), "display": display})
        return display

    rendered = re.sub(r"\{([A-Za-z0-9._:-]+)\}", sub, body)
    need(cues and not set("{}").intersection(rendered), "请使用 {指标编号}，检查占位符")
    unused = sorted(set(values) - {r["key"] for r in cues})
    return result(
        "已生成同源旁白与图注",
        {"text": rendered, "labels": cues, "unused": unused},
        "narration",
        ["有未引用指标。"] if unused else [],
        {"script.txt": rendered.encode()},
    )


def features():
    return [
        Feature(
            201,
            "原文数值定位",
            "把讲稿数值锁定到原文的字符区间和页摘要。",
            {
                "pages": ("原文页", [{"id": "P1", "body": "表一。试验耗电 28 kWh。"}]),
                "claims": (
                    "引文与指标",
                    [
                        {
                            "id": "K1",
                            "page": "P1",
                            "quote": "耗电 28 kWh",
                            "value": 28,
                            "unit": "kWh",
                        }
                    ],
                ),
            },
            anchors,
            "引文唯一，单位及数值一致，输出半开区间。",
            "同一页重复原句或改写数值均拦截。",
        ),
        Feature(
            202,
            "同量纲数据统一",
            "在图表合并前转换功率、能量、质量或时间。",
            {
                "target": ("目标单位", "kWh"),
                "readings": (
                    "各来源读数",
                    [
                        {"id": "A", "value": 3500, "unit": "Wh"},
                        {"id": "B", "value": 1.2, "unit": "MWh"},
                    ],
                ),
            },
            units,
            "输出转换值与 CSV，保留来源编号。",
            "功率和电量混用时拒绝。",
        ),
        Feature(
            203,
            "跨样本比率汇总",
            "从原始命中量和样本量重算总体比率。",
            {
                "groups": (
                    "分组命中数与总量",
                    [
                        {"id": "A", "hits": 9, "trials": 10},
                        {"id": "B", "hits": 60, "trials": 90},
                    ],
                )
            },
            weighted,
            "样本量加权，示例总命中率 69%。",
            "命中数超出试验次数时拒绝。",
        ),
        Feature(
            204,
            "百分点与增幅辨析",
            "把两个时期的比率变化拆成百分点和相对百分比。",
            {"baseline": ("基期百分数", 20), "current": ("本期百分数", 25)},
            rates,
            "示例增加 5 个百分点，相对上升 25%。",
            "基期为零时不生成相对增幅。",
        ),
        Feature(
            205,
            "推理尾延迟复核",
            "用最近秩法计算分位及超限占比。",
            {
                "latency": ("耗时序列 · ms", [100, 123, 140, 145, 320]),
                "limit": ("超限阈值 · ms", 150),
            },
            percentiles,
            "报告 P50、P90、P95、P99、最大值及样本量。",
            "负耗时拒绝，少量观测提示不稳定。",
        ),
        Feature(
            206,
            "累计表计拆分",
            "按时间顺序拆出区间增量，明确表计重置。",
            {
                "readings": (
                    "读数与重置基数",
                    [
                        {"date": "2026-01-01", "total": 100, "reset_base": None},
                        {"date": "2026-01-05", "total": 152, "reset_base": None},
                        {"date": "2026-01-06", "total": 17, "reset_base": 0},
                    ],
                )
            },
            increments,
            "跨重置只使用显式基数并标记缺口。",
            "未说明重置时禁止累计量回落。",
        ),
        Feature(
            207,
            "瀑布图贡献拆解",
            "把成本或增量拆成带起止位置的条形序列。",
            {
                "opening": ("期初值", 150),
                "drivers": (
                    "变化因素",
                    [{"id": "sales", "delta": 48}, {"id": "cost", "delta": -20}],
                ),
                "closing": ("期末值", 178),
            },
            bridge,
            "导出绘图坐标并列明残差。",
            "未闭合差额不得自动分摊。",
        ),
        Feature(
            208,
            "跨期排名轨迹",
            "生成含并列排名和名次变化的图表轨迹。",
            {
                "periods": (
                    "日期与指标序列",
                    [
                        {
                            "date": "2026-01-01",
                            "values": [
                                {"id": "A", "value": 10},
                                {"id": "B", "value": 15},
                            ],
                        },
                        {
                            "date": "2026-02-01",
                            "values": [
                                {"id": "A", "value": 18},
                                {"id": "B", "value": 18},
                            ],
                        },
                    ],
                )
            },
            ranks,
            "分值相同并列，下一名按占用位置计。",
            "日期错序、跨期成员改变均拒绝。",
        ),
        Feature(
            209,
            "长曲线保峰抽样",
            "按横轴等宽分组，保留每组最高最低点及原始索引。",
            {
                "values": ("等间隔序列", [5, 6, 2, 4, 18, 3, 7, 10]),
                "points": ("输出点数上限", 4),
            },
            simplify,
            "始末点及全局极值保留，数据量不超过限制。",
            "点数预算少于 4 时拒绝。",
        ),
        Feature(
            210,
            "旁白与图注合稿",
            "用相同来源和舍入口径生成标签、旁白及引用清单。",
            {
                "script": ("讲稿模板", "本轮首字延迟为 {K1}。"),
                "metrics": (
                    "指标表",
                    [
                        {
                            "id": "K1",
                            "value": 120.35,
                            "decimals": 1,
                            "unit": "毫秒",
                            "source": "P3",
                        }
                    ],
                ),
            },
            narration,
            "统一使用十进制半入舍入，导出纯文本。",
            "未知编号和未闭合占位符拒绝。",
        ),
    ]
