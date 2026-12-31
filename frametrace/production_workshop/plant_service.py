"""Historical maintenance evidence. No machine action or automatic approval."""

import math
from itertools import combinations
from statistics import median

from ..production_lab.industry_common import (
    array,
    check,
    number,
    positive,
    rows,
    text,
)
from .base import Task
from .plant_common import nonneg, sheet


def failures(d):
    hours = positive(d["window"])
    table = []
    last = 0
    for i, item in enumerate(array(d["repairs"], "故障起止"), 1):
        a, b = [number(v, "小时", 0, hours) for v in array(item, "区间", 2, 2)]
        check(last <= a < b, "故障区间重叠、逆序或时长为零")
        table.append([i, a, b, a - last, b - a])
        last = b
    down = math.fsum(r[-1] for r in table)
    up = hours - down
    check(up > 0, "观察期无运行时间")
    interval = up / len(table)
    restore = down / len(table)
    return sheet(
        "failures",
        "设备运行与修复",
        f"MTBF {interval:.6g} h，MTTR {restore:.6g} h",
        {
            "mtbf_h": interval,
            "mttr_h": restore,
            "availability_pct": 100 * up / hours,
            "uptime_h": up,
            "tail_h": hours - last,
            "periods": table,
        },
        "以完整窗口内运行时间除以故障数估计 MTBF，包含末段运行时间。仅允许完整修复区间，观察期无计划停机。",
        ["次序", "故障 h", "恢复 h", "前段运行 h", "修复 h"],
        table,
        bars=("h", [("平均运行", interval), ("平均修复", restore)]),
    )


def survivors(d):
    cohort = rows(d["assets"], "name hours failed", key="name")
    timeline = {}
    for item in cohort:
        check(type(item["failed"]) is bool, "failed 须为布尔值")
        timeline.setdefault(positive(item["hours"]), [0, 0])[
            int(not item["failed"])
        ] += 1
    total = len(cohort)
    survival = 1.0
    half = None
    table = []
    for t, (events, lost) in sorted(timeline.items()):
        survival *= (total - events) / total
        if survival <= 0.5 and half is None:
            half = t
        table.append([t, total, events, lost, 100 * survival])
        total -= events + lost
    return sheet(
        "survival",
        "设备删失样本寿命",
        f"观察末存续率 {100 * survival:.6g}%",
        {"survival_pct": 100 * survival, "median_h": half, "timeline": table},
        "仅右删失，按同一时点先记首次故障、再移出失访样本。中位寿命未达到用空值。",
        ["小时", "期初在险", "故障", "删失", "存续 %"],
        table,
    )


def cycling(d):
    start = 0
    table = []
    bound = positive(d["short"])
    for i, row in enumerate(array(d["runs"], "运行段"), 1):
        lo, hi = [nonneg(v) for v in array(row, "启停", 2, 2)]
        check(
            lo < hi and (not table or lo > start), "要求独立启停区间，连续运行请先合并"
        )
        table.append([i, lo, hi, hi - lo, lo - start if i > 1 else None])
        start = hi
    short = [r[0] for r in table if r[3] < bound]
    check(len(table) >= 2, "至少两次启动")
    rest = min(r[-1] for r in table[1:])
    return sheet(
        "cycles",
        "启停片段复查",
        f"{len(short)} 段短运行，最短停歇 {rest:.6g} min",
        {"short": short, "min_rest_min": rest, "runs": table},
        "只按输入的复查边界筛选，不设通用设备阈值。等于边界不计短运行。",
        ["段", "启动 min", "停止 min", "持续 min", "上次停歇 min"],
        table,
    )


def trend(d):
    values = []
    for x in array(d["readings"], "检查记录", 3, 100):
        t, g = [nonneg(v) for v in array(x, "小时、尺寸", 2, 2)]
        check(not values or t > values[-1][0], "时刻须严格递增")
        values.append([t, g])
    slope = median((v - u) / (b - a) for (a, u), (b, v) in combinations(values, 2))
    zero = median(x - slope * t for t, x in values)
    table = [[t, x, zero + slope * t, x - zero - slope * t] for t, x in values]
    return sheet(
        "trend",
        "磨损观测稳健趋势",
        f"两两斜率中位数 {slope:.6g} mm/h",
        {"slope_mm_h": slope, "intercept_mm": zero, "fit": table},
        "截距取各点反推截距的中位数，仅描述已测时段，不外推剩余寿命。",
        ["小时", "测量 mm", "拟合 mm", "残差 mm"],
        table,
    )


def temperature(d):
    vals = []
    for r in rows(d["checks"], "id ambient left right", key="id"):
        a, b, c = [
            number(r[k], "温度 °C", -273.15, 3000) for k in ["ambient", "left", "right"]
        ]
        vals.append([r["id"], b - a, c - a, b - c])
    worst = max(vals, key=lambda x: abs(x[-1]))
    return sheet(
        "rise",
        "两侧温升复核",
        f"最大两侧温差绝对值 {abs(worst[-1]):.6g} K",
        {"largest_delta_k": abs(worst[-1]), "worst": worst[0], "readings": vals},
        "同一行必须来自相同工况和采样时刻。左减右保留方向，温升以共同环境为基准。",
        ["段", "左温升 K", "右温升 K", "左减右 K"],
        vals,
        bars=(
            "最大温差段 K",
            [("左温升", worst[1]), ("右温升", worst[2]), ("左减右", worst[3])],
        ),
    )


def orders(d):
    rpm = positive(d["speed"])
    lines = []
    tolerance = nonneg(d["deviation"])
    for peak in array(d["peaks"], "频谱峰"):
        f = positive(peak)
        order = f * 60 / rpm
        nearest = math.floor(order + 0.5)
        delta = f - nearest * rpm / 60
        lines.append(
            [f, order, nearest, delta, nearest >= 1 and abs(delta) <= tolerance]
        )
    matches = [r[0] for r in lines if r[-1]]
    return sheet(
        "orders",
        "转速与频谱阶次对照",
        f"{len(matches)} 个峰接近整阶",
        {"fundamental_hz": rpm / 60, "matches_hz": matches, "lines": lines},
        "前提为同段恒速。最近整数阶须为正，半阶向上取整。接近整阶不能直接诊断故障。",
        ["峰 Hz", "阶次", "最近整数", "偏差 Hz", "容差内"],
        lines,
    )


def zero_shift(d):
    ref = positive(d["range"])
    tab = []
    for row in rows(d["checks"], "name low high", key="name"):
        low = number(row["low"])
        high = number(row["high"])
        check(high > low, "实际高点不得低于或等于低点")
        tab.append([row["name"], low, high, high - low, 100 * ((high - low) / ref - 1)])
    zero = tab[-1][1] - tab[0][1]
    shift = tab[-1][-1] - tab[0][-1]
    check(len(tab) >= 2, "需至少两次核查")
    return sheet(
        "span",
        "零点与量程漂移分离",
        f"零漂 {zero:.6g}，相对量程误差变化 {shift:.6g} 个百分点",
        {"zero_delta": zero, "span_error_delta_pp": shift, "checks": tab},
        "零点读数变化和量程误差分开，按首末两次给出的顺序比较。",
        ["记录", "低点", "高点", "实测量程", "量程误差 %"],
        tab,
    )


def pareto(d):
    groups = {}
    for r in rows(d["events"], "id fault minutes", key="id"):
        group = text(r["fault"], limit=10)
        groups[group] = groups.get(group, 0) + positive(r["minutes"])
    ranked = sorted(groups.items(), key=lambda i: (-i[1], i[0]))
    total = math.fsum(groups.values())
    at = 0
    table = []
    for name, value in ranked:
        at += value
        table.append([name, value, 100 * value / total, 100 * at / total])
    return sheet(
        "pareto",
        "停机损失类别构成",
        f"首类 {table[0][0]} 占 {table[0][2]:.6g}%",
        {"leader": table[0][0], "total_min": total, "classes": table},
        "按故障事件的归因工时相加，不推断实际停机并集。同值按名称排序，图示最多六类。",
        ["类别", "分钟", "占比 %", "累计 %"],
        table,
        bars=("min", ranked[:6]),
    )


def meter(d):
    now = nonneg(d["hours"])
    plan = []
    for r in rows(d["items"], "id baseline period", key="id"):
        base = number(r["baseline"], "上次表数", 0, now)
        period = positive(r["period"])
        delta = now - base
        ratio = delta / period
        cycles = math.floor(ratio)
        if math.isclose(ratio, round(ratio), abs_tol=1e-10, rel_tol=0):
            cycles = round(ratio)
        plan.append([r["id"], base, base + period, cycles, base + period - now])
    plan.sort(key=lambda row: row[-1])
    due = [row[0] for row in plan if row[3] > 0]
    return sheet(
        "service",
        "累计小时复检窗口",
        f"已到记录周期 {len(due)} 项",
        {"due": due, "schedule": plan},
        "无表计回零。按给定周期筛选已到表数的复核任务，不签发检修结论。",
        ["项目", "上次 h", "下次 h", "已满周期", "离首次到期 h"],
        plan,
    )


def recurrence(d):
    span = positive(d["window"])
    prior = {}
    table = []
    for r in rows(d["events"], "ticket asset symptom start end", key="ticket"):
        key = text(r["asset"]), text(r["symptom"])
        a, b = nonneg(r["start"]), nonneg(r["end"])
        check(b > a, "工单结束应晚于开始")
        if key in prior:
            ref, last = prior[key]
            check(a >= last, "同设备同现象工单重叠或倒序")
            if a - last <= span:
                table.append([*key, ref, r["ticket"], a - last])
        prior[key] = (r["ticket"], b)
    return sheet(
        "recurrence",
        "返修事件候选追踪",
        f"同设备同现象 {len(table)} 组待核",
        {"pairs": table, "count": len(table)},
        "按给定时间窗口取最近一次关闭记录，只提示候选，未判定根因。",
        ["设备", "现象", "上次", "本次", "相隔 h"],
        table,
    )


def features():
    return [
        Task(
            441,
            "机组故障与修复间隔",
            "用完整观察窗和已关闭故障复算运行时长与平均修复",
            {
                "window": ("观察窗 h", 96),
                "repairs": ("故障起止 h", [[20, 23], [60, 65]]),
            },
            failures,
            "MTBF 44 h，MTTR 4 h，末段计入",
            "窗口外区间拒绝",
        ),
        Task(
            442,
            "删失观察寿命复核",
            "按首次故障与失访时间估计阶梯存续率",
            {
                "assets": (
                    "样机编号、观察小时、是否已故障",
                    [
                        {"name": "A", "hours": 20, "failed": True},
                        {"name": "B", "hours": 20, "failed": False},
                        {"name": "C", "hours": 40, "failed": True},
                        {"name": "D", "hours": 60, "failed": False},
                    ],
                )
            },
            survivors,
            "末存续率 37.5%，中位寿命 40 h",
            "非布尔故障标签拒绝",
        ),
        Task(
            443,
            "启停短段与停歇扫描",
            "标出短于所给复查界限的运行段及最短停歇",
            {
                "runs": ("各次启停分钟", [[1, 20], [26, 29], [32, 48]]),
                "short": ("短段分钟界限", 5),
            },
            cycling,
            "第 2 段短，最短停歇 3 min",
            "运行段重叠拒绝",
        ),
        Task(
            444,
            "磨损测量稳健斜率",
            "计算两两斜率中位数并列出各点拟合残差",
            {
                "readings": (
                    "工时 h、累计磨损 mm",
                    [[0, 1], [10, 1.1], [20, 3], [30, 1.3], [40, 1.4]],
                )
            },
            trend,
            "离群点下仍为 0.01 mm/h",
            "时刻重复拒绝",
        ),
        Task(
            445,
            "两侧温升与环境对照",
            "在每次环境温度基准上比较并保留最高差异段",
            {
                "checks": (
                    "编号、环境及两侧温度 °C",
                    [
                        {"id": "A", "ambient": 20, "left": 45, "right": 40},
                        {"id": "B", "ambient": 30, "left": 52, "right": 60},
                    ],
                )
            },
            temperature,
            "B 段左减右为 -8 K",
            "段名重复拒绝",
        ),
        Task(
            446,
            "旋转频谱整阶标记",
            "以试验转速为基频换算已给峰值，按频差筛选",
            {
                "speed": ("转速 rpm", 1500),
                "peaks": ("谱峰 Hz", [24.8, 50, 67]),
                "deviation": ("频差 Hz", 0.5),
            },
            orders,
            "基频 25 Hz，前两项入围",
            "零转速拒绝",
        ),
        Task(
            447,
            "示值零漂与量程分解",
            "消除平移误差，比较首末次相对量程误差",
            {
                "range": ("同单位标称量程", 100),
                "checks": (
                    "记录、低点、高点",
                    [
                        {"name": "初", "low": 1, "high": 101},
                        {"name": "末", "low": 3, "high": 105},
                    ],
                ),
            },
            zero_shift,
            "零点增加 2，量程误差增加 2 个百分点",
            "仅有单次测量拒绝",
        ),
        Task(
            448,
            "停机损失排列复核",
            "按事件归因合计各类分钟数、占比和累计占比",
            {
                "events": (
                    "事件、类别、分钟",
                    [
                        {"id": "A", "fault": "输送", "minutes": 20},
                        {"id": "B", "fault": "驱动", "minutes": 40},
                        {"id": "C", "fault": "输送", "minutes": 40},
                    ],
                )
            },
            pareto,
            "输送 60 min，累计总计 100 min",
            "负时长拒绝",
        ),
        Task(
            449,
            "累计表数检修到期表",
            "按各自上次检修表数与周期筛选并排序",
            {
                "hours": ("当前累计 h", 1200),
                "items": (
                    "项目、上次表数 h、周期 h",
                    [
                        {"id": "A", "baseline": 100, "period": 500},
                        {"id": "B", "baseline": 950, "period": 250},
                        {"id": "C", "baseline": 1100, "period": 200},
                    ],
                ),
            },
            meter,
            "A 满两周期，B 刚到期，C 剩 100 h",
            "上次表数晚于当前拒绝",
        ),
        Task(
            450,
            "同症状返修关联",
            "按设备和故障标记找出关闭后再次报障的工单对",
            {
                "window": ("回看窗口 h", 24),
                "events": (
                    "工单、设备、症状和起止小时",
                    [
                        {
                            "ticket": "001",
                            "asset": "P1",
                            "symptom": "异响",
                            "start": 1,
                            "end": 5,
                        },
                        {
                            "ticket": "002",
                            "asset": "P2",
                            "symptom": "异响",
                            "start": 8,
                            "end": 9,
                        },
                        {
                            "ticket": "003",
                            "asset": "P1",
                            "symptom": "异响",
                            "start": 26,
                            "end": 29,
                        },
                    ],
                ),
            },
            recurrence,
            "001 到 003 相隔 21 h，P2 不串入",
            "同组工单时间交叉拒绝",
        ),
    ]
