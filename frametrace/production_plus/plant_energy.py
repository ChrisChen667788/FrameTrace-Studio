"""Measured energy accounts and geometric water-network worksheets."""

import math
from itertools import pairwise

from ..production_lab.industry_common import (
    array,
    check,
    graph,
    number,
    positive,
    rows,
    text,
    vector,
    worksheet,
)
from .base import Result, Task


def travel(d):
    q = positive(d["flow"]) / 3600
    total = 0
    data = []
    for r in rows(d["pipes"], "id length bore", key="id"):
        area = math.pi * (positive(r["bore"]) / 2000) ** 2
        volume = area * positive(r["length"])
        total += volume
        data.append([r["id"], volume, q / area, volume / q, total / q])
    return Result(
        f"串联总容积 {total:.6g} m³，名义通过时间 {total / q:.6g} s",
        {"volume_m3": total, "transit_s": total / q, "segments": data},
        ["按满管、定常等流量的几何置换计算，忽略混合与支路。"],
        {
            "transit.csv": worksheet(
                ["管段", "容积 m³", "均速 m/s", "时长 s", "累计 s"], data
            )
        },
    )


def water(d):
    ledger = {
        r["id"]: [0, 0, number(r["external"]), number(r["delta"])]
        for r in rows(d["nodes"], "id external delta", 2, key="id")
    }
    for r in rows(d["links"], "id start end volume", key="id"):
        a, b = text(r["start"]), text(r["end"])
        check(a in ledger and b in ledger and a != b, "水量表端点无效")
        volume = number(r["volume"], "净流量")
        if volume < 0:
            a, b = b, a
        ledger[a][1] += abs(volume)
        ledger[b][0] += abs(volume)
    limit = number(d["limit"], "允许残差", 0)
    audit = [[k, i, o, s, t, i - o + s - t] for k, (i, o, s, t) in ledger.items()]
    flagged = [r[0] for r in audit if abs(r[-1]) > limit + 1e-9]
    return Result(
        f"节点水量差异超限 {len(flagged)} 处",
        {
            "nodes": audit,
            "flagged": flagged,
            "residual_m3": math.fsum(r[-1] for r in audit),
        },
        ["同一时段的体积账，反向读数自动换向。残差不能单独证明泄漏。"],
        {
            "water.csv": worksheet(
                [
                    "节点",
                    "流入 m³",
                    "流出 m³",
                    "外部净注入 m³",
                    "库存变化 m³",
                    "残差 m³",
                ],
                audit,
            )
        },
    )


def elbows(d):
    pts = [vector(p) for p in array(d["points"], "交点", 2)]
    radius = positive(d["radius"])
    lengths = [math.dist(a, b) for a, b in pairwise(pts)]
    check(min(lengths) > 1e-6, "相邻端点重合")
    unit = [
        [(y - x) / length for x, y in zip(a, b, strict=True)]
        for (a, b), length in zip(pairwise(pts), lengths, strict=True)
    ]
    tangents = [0]
    bends = []
    for i, (u, v) in enumerate(pairwise(unit), 1):
        angle = math.acos(
            max(-1, min(1, math.fsum(x * y for x, y in zip(u, v, strict=True))))
        )
        check(angle < math.pi - 1e-7, "折返方向无法放置圆弧")
        setback = radius * math.tan(angle / 2)
        tangents.append(setback)
        bends.append([i, math.degrees(angle), setback, radius * angle])
    tangents.append(0)
    straight = [
        length - tangents[i] - tangents[i + 1] for i, length in enumerate(lengths)
    ]
    check(min(straight) >= -1e-8, "圆弧切线占用同一直段过长")
    straight = [max(0, v) for v in straight]
    total = math.fsum(straight) + math.fsum(r[-1] for r in bends)
    return Result(
        f"圆弧过渡后中心线长 {total:.6g} mm",
        {"length_mm": total, "straights_mm": straight, "bends": bends},
        ["统一中心线半径，交点从 0 编号。只计算局部相切，不排查远段相撞。"],
        {"elbows.csv": worksheet(["交点", "转角 °", "单侧退距 mm", "弧长 mm"], bends)},
    )


def cladding(d):
    area = volume = 0
    audit = []
    for r in rows(d["runs"], "id od layer length", key="id"):
        radius = positive(r["od"]) / 2000
        t = positive(r["layer"]) / 1000
        length = positive(r["length"])
        curved = 2 * math.pi * (radius + t) * length
        shell = math.pi * t * (2 * radius + t) * length
        area += curved
        volume += shell
        audit.append([r["id"], curved, shell])
    return Result(
        f"圆柱段外护面积 {area:.6g} m²",
        {"area_m2": area, "volume_m3": volume, "runs": audit},
        ["只含直管净尺寸，不计端面、附件、搭接或损耗。"],
        {"insulation.csv": worksheet(["管段", "外护面积 m²", "夹层净体积 m³"], audit)},
    )


def storage(d):
    cap = positive(d["capacity"])
    state = number(d["initial"], "初始存量", 0, cap)
    a, b, r = [
        number(x, "百分比", 1e-5, 100) / 100
        for x in array(d["factors"], "效率与保持率", 3, 3)
    ]
    states = []
    for i, v in enumerate(array(d["hours"], "逐小时净交换量", 1, 744), 1):
        v = number(v)
        retained = state * r
        updated = retained + v * (a if v >= 0 else 1 / b)
        check(-1e-8 <= updated <= cap + 1e-8, f"第 {i} 小时存量越界")
        updated = max(0, min(updated, cap))
        states.append([i, state, v, state + v - updated, updated])
        state = updated
    return Result(
        f"期末存量 {state:.6g} kWh",
        {
            "final_kwh": state,
            "loss_kwh": math.fsum(s[3] for s in states),
            "trace": states,
        },
        ["每小时先计静置损耗，再计末端一次净交换。输入正数充入，负数表示对外供出。"],
        {
            "storage.csv": worksheet(
                ["小时", "期初 kWh", "外部净输入 kWh", "损耗 kWh", "期末 kWh"], states
            )
        },
    )


def mix(d):
    sources = []
    for r in rows(d["feeds"], "id kg cp temp", 2, key="id"):
        mass = positive(r["kg"])
        sources.append(
            [
                r["id"],
                mass * positive(r["cp"]),
                number(r["temp"], "温度", -273.15, 3000),
            ]
        )
    mean = math.fsum(w * t for _, w, t in sources) / math.fsum(w for _, w, _ in sources)
    heat = [[k, w * (mean - t)] for k, w, t in sources]
    return Result(
        f"混合温度 {mean:.6g} °C",
        {
            "mixed_c": mean,
            "heat_kj": heat,
            "residual_kj": math.fsum(v for _, v in heat),
        },
        ["采用给定常比热、绝热且无相变的演示条件。正值为吸热。"],
    )


def submeters(d):
    values = {}
    parents = {}
    for r in rows(d["meters"], "id parent kwh", key="id"):
        k = r["id"]
        values[k] = number(r["kwh"], "用量", 0)
        parents[k] = [text(r["parent"])] if r["parent"] != "" else []
    order = graph(values, parents)
    roots = [k for k in order if not parents[k]]
    check(len(roots) == 1, "须有一个总表")
    audit = []
    for k in order:
        subs = [values[i] for i in values if parents[i] == [k]]
        sub = math.fsum(subs)
        audit.append([k, values[k], sub, values[k] - sub, "上级" if subs else "末端"])
    issues = [r[0] for r in audit if r[3] < -1e-9]
    return Result(
        f"共 {len(audit)} 只表，{len(issues)} 处下级和超过上级",
        {"root_kwh": values[roots[0]], "over": issues, "meters": audit},
        ["每层只扣直属子表，末端用量全额保留。内部差额可能包含未分表负荷。"],
        {
            "meters.csv": worksheet(
                ["表号", "表计 kWh", "直属子表 kWh", "本级差额 kWh", "类型"], audit
            )
        },
    )


def diversity(d):
    curves = {}
    for r in rows(d["loads"], "id kw", least=2, most=60, key="id"):
        curves[r["id"]] = [
            number(x, "有功负荷", 0) for x in array(r["kw"], "时段", 2, 744)
        ]
    check(len({len(c) for c in curves.values()}) == 1, "采样列数不一致")
    sums = [math.fsum(col) for col in zip(*curves.values(), strict=True)]
    peak = max(sums)
    individual = math.fsum(max(c) for c in curves.values())
    periods = [i for i, v in enumerate(sums) if math.isclose(v, peak, rel_tol=1e-12)]
    return Result(
        f"总负荷峰值 {peak:g} kW",
        {
            "peak_kw": peak,
            "sum_of_peaks_kw": individual,
            "coincidence": peak / individual if individual else None,
            "peak_indices": periods,
        },
        ["时段须事先对齐，序号从 0 开始。零总负荷时不报告比值。"],
        {"coincidence.csv": worksheet(["时段", "合计 kW"], enumerate(sums))},
    )


def branches(d):
    source = text(d["source"])
    total = positive(d["flow"])
    parents = {source: []}
    outgoing = {}
    for r in rows(d["lines"], "id start end share", key="id"):
        a, b = text(r["start"]), text(r["end"])
        parents.setdefault(a, [])
        parents.setdefault(b, []).append(a)
        outgoing.setdefault(a, []).append(
            (r["id"], b, number(r["share"], "分配比例", 0, 100))
        )
    order = graph(parents, parents)
    check([x for x in order if not parents[x]] == [source], "只能有一个已登记的源点")
    amount = dict.fromkeys(order, 0)
    amount[source] = total
    flows = []
    for k, links in ((k, outgoing[k]) for k in order if k in outgoing):
        check(
            abs(math.fsum(r[2] for r in links) - 100) < 1e-9,
            "同一节点分配率之和须为 100%",
        )
        for tag, dst, share in links:
            v = amount[k] * share / 100
            amount[dst] += v
            flows.append([tag, k, dst, v])
    terminal = [[k, amount[k]] for k in order if k not in outgoing]
    return Result(
        f"分配至 {len(terminal)} 个末端",
        {"lines": flows, "outlets": terminal},
        ["仅按已知比例分流和汇合，无蓄积、不反推压差或管径。"],
        {"branches.csv": worksheet(["管号", "起点", "终点", "流量 m³/h"], flows)},
    )


def pump(d):
    rho = positive(d["density"])
    data = []
    for r in rows(d["readings"], "id flow head input", key="id"):
        kw = (
            rho
            * 9.80665
            * number(r["flow"], "体积流量", 0)
            * number(r["head"], "扬程", 0)
            / 3.6e6
        )
        supply = positive(r["input"])
        data.append([r["id"], supply, kw, kw * 100 / supply])
    issues = [r[0] for r in data if r[3] > 100 + 1e-9]
    return Result(
        f"有 {len(issues)} 个时点水力输出高于输入",
        {"readings": data, "review": issues},
        ["按同一时点总扬程、流量和整机输入有功计算，仅供单位与记录核对。"],
        {"hydraulic.csv": worksheet(["样点", "输入 kW", "水力 kW", "比值 %"], data)},
    )


def features():
    return [
        Task(
            281,
            "串联满管置换时间",
            "按逐段内径和流量累计管内容积及置换时间",
            {
                "flow": ("流量 m³/h", 36),
                "pipes": (
                    "管段、长 m 与内径 mm",
                    [
                        {"id": "A", "length": 10, "bore": 100},
                        {"id": "B", "length": 5, "bore": 200},
                    ],
                ),
            },
            travel,
            "各段置换时长之和等于总容积除以秒流量",
            "流量为零拒绝",
        ),
        Task(
            282,
            "水网反向表计平衡",
            "按带方向的净体积和节点库存变化分摊残差",
            {
                "nodes": (
                    "节点、外界净注入和库存增量 m³",
                    [
                        {"id": "池", "external": 12, "delta": 2},
                        {"id": "用户", "external": -10, "delta": 0},
                    ],
                ),
                "links": (
                    "管号、起终点、带符号体积 m³",
                    [{"id": "L", "start": "用户", "end": "池", "volume": -10}],
                ),
                "limit": ("绝对残差界限 m³", 0.1),
            },
            water,
            "内部流量在全网汇总时抵消",
            "未登记端点拒绝",
        ),
        Task(
            283,
            "空间弯管中心线展开",
            "按三维交点退让两侧切线并加回圆弧长度",
            {
                "points": (
                    "中心线交点 XYZ mm",
                    [[0, 0, 0], [100, 0, 0], [100, 0, 100]],
                ),
                "radius": ("统一中心线半径 mm", 20),
            },
            elbows,
            "直段扣除相邻弯头各自的切线占长",
            "相邻弯头挤占直段拒绝",
        ),
        Task(
            284,
            "管道包覆净用量",
            "分段计算圆柱夹层体积与外圆柱面积",
            {
                "runs": (
                    "管号、外径 mm、层厚 mm、长 m",
                    [{"id": "R", "od": 100, "layer": 20, "length": 10}],
                )
            },
            cladding,
            "按外径加两倍层厚计算外护层面积",
            "层厚为零拒绝",
        ),
        Task(
            285,
            "逐时储能损耗账",
            "跟踪静置、充入、供出三类损耗与剩余存量",
            {
                "capacity": ("标称容量 kWh", 100),
                "initial": ("期初 kWh", 40),
                "factors": ("充入效率、供出效率和逐时保持率 %", [90, 80, 100]),
                "hours": ("逐小时外界净输入 kWh", [20, -8]),
            },
            storage,
            "期初加净输入减累计损耗等于期末",
            "任一小时存量越界拒绝",
        ),
        Task(
            286,
            "多股热容量混合",
            "由各股质量、比热与温度核对绝热混合能量",
            {
                "feeds": (
                    "流股、kg、比热 kJ/(kg·K) 和温度 °C",
                    [
                        {"id": "甲", "kg": 10, "cp": 4, "temp": 60},
                        {"id": "乙", "kg": 10, "cp": 2, "temp": 30},
                    ],
                )
            },
            mix,
            "各股吸放热代数和近零",
            "非正比热拒绝",
        ),
        Task(
            287,
            "总分表逐层抵扣",
            "按表计父子关系查找本级未分摊电量与倒挂",
            {
                "meters": (
                    "表号、父表和同周期电量 kWh，根表父项留空",
                    [
                        {"id": "总", "parent": "", "kwh": 100},
                        {"id": "区", "parent": "总", "kwh": 80},
                        {"id": "机", "parent": "区", "kwh": 30},
                    ],
                )
            },
            submeters,
            "各层差额加所有末端用量还原总表",
            "环路或多根拒绝",
        ),
        Task(
            288,
            "负荷同时率复核",
            "对齐多条功率序列，比较同刻峰值与单项峰值之和",
            {
                "loads": (
                    "设备与同步采样 kW",
                    [{"id": "A", "kw": [8, 4, 1]}, {"id": "B", "kw": [1, 6, 4]}],
                )
            },
            diversity,
            "并列峰值保留全部下标",
            "不同采样长度拒绝",
        ),
        Task(
            289,
            "分支管网汇流账",
            "按给定支路比例将源流量逐层分配到汇合点与末端",
            {
                "source": ("唯一源点", "源"),
                "flow": ("入口 m³/h", 50),
                "lines": (
                    "管号、起终点与分配百分比",
                    [
                        {"id": "A", "start": "源", "end": "一", "share": 60},
                        {"id": "B", "start": "源", "end": "二", "share": 40},
                        {"id": "C", "start": "一", "end": "汇", "share": 100},
                        {"id": "D", "start": "二", "end": "汇", "share": 100},
                    ],
                ),
            },
            branches,
            "先合流再分配，末端总量守恒",
            "回路或分配率不闭合拒绝",
        ),
        Task(
            290,
            "泵组水力功率核对",
            "用同期流量、总扬程和密度回算输出与输入之比",
            {
                "density": ("密度 kg/m³", 1000),
                "readings": (
                    "测点、流量 m³/h、总扬程 m 与输入 kW",
                    [{"id": "P", "flow": 360, "head": 10, "input": 12}],
                ),
            },
            pump,
            "保留超过百分之百的记录供追溯",
            "输入有功为零拒绝",
        ),
    ]
