"""511–520. Synthetic service events only, with explicit clocks and counting bases."""

import math
from collections import defaultdict

from ..production_lab.delivery_common import (
    code,
    codes,
    day,
    flag,
    integer,
    need,
    rows,
    seq,
)
from ..production_plus.ops_common import ratio, unique
from .base import Task
from .ops_table import amount, ceildiv, positive, table


def windows(d):
    cases = amount(d["cases"])
    lanes = integer(d["lanes"], 1, 10000)
    segment = positive(d["case_seconds"])
    overhead = amount(d["startup_seconds"])
    # Each lane finishes integral cases. Spare seconds cannot move to another lane.
    out = []
    snap = {}
    for h in (4, 8, 24):
        seconds = max(0, h * 3600 - overhead)
        capacity = lanes * (seconds // segment)
        done = min(cases, capacity)
        left = cases - done
        snap[f"done_{h}h"] = done
        snap[f"backlog_{h}h"] = left
        out.append(
            (
                h,
                capacity,
                done,
                left,
                ceildiv(cases, seconds // segment)
                if seconds >= segment
                else (None if cases else 0),
            )
        )
    return table(
        "clearance-windows",
        f"4、8、24 小时各完成 {out[0][2]}、{out[1][2]}、{out[2][2]} 件",
        "hours capacity completed backlog lanes_needed",
        out,
        **snap,
        warnings=[
            "三列为从同一时刻开始的独立情景，无新到件。每通道先完成一次启动，不跨通道合并零头。"
        ],
    )


def reserved(d):
    total = positive(d["slots"])
    groups = rows(d["queues"], "id demand reserved", "id")
    allocation = {}
    floors = {}
    for r in groups:
        floor = amount(r["reserved"])
        floors[r["id"]] = floor
        allocation[r["id"]] = min(amount(r["demand"]), floor)
    need(sum(floors.values()) <= total, "预留工位合计超额")
    left = total - sum(allocation.values())
    out = []
    for r in groups:
        n = allocation[r["id"]]
        extra = min(left, r["demand"] - n)
        left -= extra
        out.append((r["id"], n, extra, n + extra, r["demand"] - n - extra))
    return table(
        "reserved-lanes",
        f"实际使用 {total - left} 席，余 {left} 席",
        "queue protected shared total short",
        out,
        idle=left,
        short=sum(r[-1] for r in out),
    )


def deadline(d):
    t = amount(d["now"])
    work = rows(d["cases"], "id duration due", "id")
    for r in work:
        positive(r["duration"])
        amount(r["due"])
    out = []
    for r in sorted(work, key=lambda r: r["due"]):
        stop = t + r["duration"]
        out.append((r["id"], t, stop, r["due"], max(0, stop - r["due"])))
        t = stop
    return table(
        "deadline-sequence",
        f"顺序处理有 {sum(x[-1] > 0 for x in out)} 件预计迟交",
        "case start finish due late",
        out,
        max_late=max(r[-1] for r in out),
        warnings=["单工位、所有任务已就绪。截止相同保持输入顺序。"],
    )


def cutoff(d):
    days = []
    for r in rows(d["calendar"], "date open cutoff"):
        stamp = day(r["date"])
        need(
            not days or stamp.toordinal() == days[-1][0].toordinal() + 1,
            "日历须连续且递增",
        )
        days.append((stamp, flag(r["open"]), integer(r["cutoff"], 0, 1440)))
    out = []
    for r in rows(d["events"], "id date minute", "id"):
        stamp = day(r["date"])
        minute = integer(r["minute"], 0, 1439)
        pos = (stamp - days[0][0]).days
        need(0 <= pos < len(days), "事件不在给定日历内")
        # A date with a midnight cutoff has no available submission slot.
        chosen = next(
            (
                dt
                for dt, yes, limit in days[pos:]
                if yes and (minute if dt == stamp else 0) < limit
            ),
            None,
        )
        out.append(
            (
                r["id"],
                r["date"],
                chosen.isoformat() if chosen else None,
                (chosen - stamp).days if chosen else None,
            )
        )
    return table(
        "submission-day",
        f"{sum(r[-1] is None for r in out)} 笔需补日历",
        "id submitted business_day postponed_days",
        out,
        delayed=sum(bool(r[-1]) for r in out),
        unassigned=sum(r[-1] is None for r in out),
    )


def aging(d):
    now = amount(d["as_of"])
    edges = [positive(x) for x in seq(d["edges"], 1, 40)]
    need(edges == sorted(set(edges)), "时间分界应严格递增")
    piles = [[] for _ in range(len(edges) + 1)]
    before = 0
    for r in rows(d["cases"], "id opened closed", "id"):
        start = amount(r["opened"])
        end = r["closed"]
        if end is not None:
            integer(end, start, 10**8)
        if start > now:
            continue
        if end is not None and end <= now:
            before += 1
            continue
        age = now - start
        index = sum(age >= v for v in edges)
        piles[index].append(r["id"])
    out = [
        (
            0 if not i else edges[i - 1],
            edges[i] if i < len(edges) else None,
            len(p),
            " ".join(p),
        )
        for i, p in enumerate(piles)
    ]
    active = sum(len(p) for p in piles)
    return table(
        "open-age",
        f"截面上未结 {active} 件，已结 {before} 件",
        "from until cases ids",
        out,
        open=active,
        closed=before,
    )


def erlang(d):
    # Erlang B recurrence avoids a factorial or power overflow in Erlang C.
    load = amount(d["arrivals_hour"]) * positive(d["mean_seconds"]) / 3600
    start = integer(d["agents"], 1, 2000)
    target = amount(d["wait_seconds"])
    out = []
    b = 1.0
    for n in range(1, start + 4):
        b = load * b / (n + load * b)
        if n < start:
            continue
        rho = load / n
        wait = service = queue = None
        if rho < 1:
            wait = b / (1 - rho + rho * b)
            service = 1 - wait * math.exp(-(n - load) * target / d["mean_seconds"])
            queue = wait * d["mean_seconds"] / (n - load)
        out.append((n, round(rho, 6), rho < 1, wait, service, queue))
    return table(
        "service-level",
        f"四档配置中 {sum(r[2] for r in out)} 档有稳态解",
        "agents utilization stable p_wait p_within mean_queue_seconds",
        out,
        unstable=sum(not r[2] for r in out),
        warnings=[
            "M/M/c 稳态估算，假定独立泊松到达、指数服务、无限等候且不放弃。负载不低于坐席数时不推算等待。"
        ],
    )


def funnel(d):
    enrolled = set(codes(d["cohort"]))
    remaining = enrolled.copy()
    out = []
    for r in rows(d["stages"], "id passed", "id"):
        passed = set(codes(r["passed"], 0))
        need(passed <= enrolled, "存在不属于此批次的通过编号")
        kept = remaining & passed
        out.append(
            (
                r["id"],
                len(remaining),
                len(kept),
                len(remaining - kept),
                len(passed - remaining),
                ratio(len(kept), len(remaining)),
            )
        )
        remaining = kept
    return table(
        "cohort-gates",
        f"全程连续完成 {len(remaining)} 件",
        "stage entered completed lost skipped rate",
        out,
        completed=sorted(remaining),
        skips=sum(r[4] for r in out),
    )


def retries(d):
    grouped = defaultdict(list)
    seen = set()
    for r in rows(d["attempts"], "id attempt result seconds"):
        case = code(r["id"])
        no = positive(r["attempt"])
        unique(seen, (case, no))
        need(r["result"] in ("ok", "retry", "reject"), "未知处理结果")
        grouped[case].append((no, r["result"], positive(r["seconds"])))
    out = []
    for key, series in sorted(grouped.items()):
        events = sorted(series)
        need(
            all(i == v[0] for i, v in enumerate(events, 1))
            and all(v[1] == "retry" for v in events[:-1]),
            "尝试次序不连续，或结束后又处理",
        )
        total = sum(e[2] for e in events)
        out.append((key, len(events), events[-1][1], total, total - events[0][2]))
    return table(
        "retry-labor",
        f"{len(out)} 件业务重复处理耗时 {sum(r[-1] for r in out)} 秒",
        "case attempts outcome seconds retry_seconds",
        out,
        extra_seconds=sum(r[-1] for r in out),
        open=sum(r[2] == "retry" for r in out),
    )


def handoff(d):
    cases = defaultdict(list)
    for r in rows(d["owners"], "case team start stop"):
        a = amount(r["start"])
        b = integer(r["stop"], a + 1, 10**8)
        cases[code(r["case"])].append((a, b, code(r["team"])))
    out = []
    for case, periods in sorted(cases.items()):
        sequence = sorted(periods)
        need(len(sequence) == len(set(sequence)), "重复归属区间")
        current = sequence[0]
        for nxt in sequence[1:]:
            delta = nxt[0] - current[1]
            out.append(
                (
                    case,
                    current[2],
                    nxt[2],
                    max(delta, 0),
                    max(0, min(current[1], nxt[1]) - nxt[0]),
                )
            )
            if nxt[1] > current[1]:
                current = nxt
    return table(
        "assignment-gaps",
        f"发现 {sum(r[3] > 0 for r in out)} 段归属空档",
        "case previous next gap overlap",
        out,
        gap_minutes=sum(r[3] for r in out),
        overlap_count=sum(r[4] > 0 for r in out),
    )


def quotas(d):
    n = positive(d["slots"])
    categories = rows(d["categories"], "id weight", "id")
    weights = [positive(x["weight"]) for x in categories]
    denom = sum(weights)
    parts = [divmod(n * w, denom) for w in weights]
    extra = n - sum(p[0] for p in parts)
    winners = set(
        sorted(range(len(parts)), key=lambda i: (-parts[i][1], categories[i]["id"]))[
            :extra
        ]
    )
    out = [
        (
            r["id"],
            parts[i][0],
            parts[i][1],
            int(i in winners),
            parts[i][0] + (i in winners),
        )
        for i, r in enumerate(categories)
    ]
    return table(
        "category-quota",
        f"{n} 个审核名额按最大余数分配",
        "category floor remainder bonus quota",
        out,
        allocated=sum(r[-1] for r in out),
        denominator=denom,
    )


def features():
    return [
        Task(
            511,
            "三档时窗清件试算",
            "按独立通道复算从同一起点开始的 4、8、24 小时处理能力和积压。",
            {
                "cases": ("待处理件数", 1800),
                "lanes": ("并发通道", 3),
                "case_seconds": ("每件处理秒数", 120),
                "startup_seconds": ("每通道启动秒数", 600),
            },
            windows,
            "三个时窗完成 345、705、1800 件。",
            "通道为零或耗时为零拒绝。",
        ),
        Task(
            512,
            "保留工位再分配",
            "先满足各队列保留名额，未使用份额按队列顺序分给缺口。",
            {
                "slots": ("工位总数", 8),
                "queues": (
                    "按优先级填写需求和预留",
                    [
                        {"id": "A", "demand": 2, "reserved": 4},
                        {"id": "B", "demand": 8, "reserved": 3},
                    ],
                ),
            },
            reserved,
            "B 获得 6 席，仍缺 2 席。",
            "合计预留超额拒绝。",
        ),
        Task(
            513,
            "到期顺序试排",
            "按绝对截止时刻排序，输出各工单起止分钟与迟交量。",
            {
                "now": ("当前分钟", 20),
                "cases": (
                    "工单时长及截止分钟",
                    [
                        {"id": "A", "duration": 5, "due": 30},
                        {"id": "B", "duration": 8, "due": 28},
                    ],
                ),
            },
            deadline,
            "B 先完成，A 迟交 3 分钟。",
            "非正工时拒绝。",
        ),
        Task(
            514,
            "截单日归属",
            "以输入的连续营业日历和当日截止分钟确定实际受理日期。",
            {
                "calendar": (
                    "营业日与截单分钟",
                    [
                        {"date": "2026-03-01", "open": True, "cutoff": 900},
                        {"date": "2026-03-02", "open": False, "cutoff": 0},
                        {"date": "2026-03-03", "open": True, "cutoff": 900},
                    ],
                ),
                "events": (
                    "提交日期和当日分钟",
                    [{"id": "X", "date": "2026-03-01", "minute": 900}],
                ),
            },
            cutoff,
            "截止点提交顺延两天。",
            "断裂日历拒绝，未来无营业日则留空。",
        ),
        Task(
            515,
            "积压账龄分段",
            "还原指定分钟的在办队列，按左闭右开区间统计待办时长。",
            {
                "as_of": ("截面分钟", 120),
                "edges": ("时长分界分钟", [30, 60]),
                "cases": (
                    "开单与关闭分钟，未结填 null",
                    [
                        {"id": "A", "opened": 60, "closed": None},
                        {"id": "B", "opened": 90, "closed": 120},
                        {"id": "C", "opened": 100, "closed": 130},
                    ],
                ),
            },
            aging,
            "两件未结，A 已满 60 分钟。",
            "关闭早于开单拒绝。",
        ),
        Task(
            516,
            "稳态坐席等待概率",
            "用 Erlang C 逐档估计新增一至三席对响应概率的影响。",
            {
                "arrivals_hour": ("每小时平均到件数", 60),
                "mean_seconds": ("平均处理秒数", 120),
                "agents": ("现有坐席", 2),
                "wait_seconds": ("目标等待秒数", 30),
            },
            erlang,
            "两席无稳态解，三席起可计算。",
            "平均时长为零拒绝。",
        ),
        Task(
            517,
            "同批连续通过漏斗",
            "逐阶段追踪同批编号的连续通过率并标明跳步。",
            {
                "cohort": ("同批业务编号", ["A", "B", "C"]),
                "stages": (
                    "按顺序填写阶段与已通过编号",
                    [
                        {"id": "S1", "passed": ["A", "B"]},
                        {"id": "S2", "passed": ["B", "C"]},
                    ],
                ),
            },
            funnel,
            "B 全程连续，C 后续跳步。",
            "批次外编号拒绝。",
        ),
        Task(
            518,
            "重复处理工时核算",
            "按工单复原重试链，隔离首次处理与重复处理用时。",
            {
                "attempts": (
                    "尝试序号、结果与耗时秒",
                    [
                        {"id": "X", "attempt": 1, "result": "retry", "seconds": 9},
                        {"id": "X", "attempt": 2, "result": "ok", "seconds": 6},
                    ],
                )
            },
            retries,
            "总耗时 15 秒，重试占 6 秒。",
            "尝试跳号或终态后重试拒绝。",
        ),
        Task(
            519,
            "归属交接空档",
            "追踪工单岗位覆盖的最远边界，核对无人归属和重叠交接。",
            {
                "owners": (
                    "归属起止分钟，结束不含",
                    [
                        {"case": "C", "team": "A", "start": 0, "stop": 20},
                        {"case": "C", "team": "B", "start": 5, "stop": 10},
                        {"case": "C", "team": "D", "start": 23, "stop": 30},
                    ],
                )
            },
            handoff,
            "嵌套区间不缩短覆盖，空档 3 分钟。",
            "相同归属重复登记拒绝。",
        ),
        Task(
            520,
            "分类审核配额",
            "按类别权重用最大余数法分派整数名额，同余数按编号排序。",
            {
                "slots": ("审核总数", 11),
                "categories": (
                    "类别与权重",
                    [
                        {"id": "A", "weight": 2},
                        {"id": "B", "weight": 1},
                        {"id": "C", "weight": 1},
                    ],
                ),
            },
            quotas,
            "A、B、C 分别为 5、3、3。",
            "权重为零或重复类别拒绝。",
        ),
    ]
