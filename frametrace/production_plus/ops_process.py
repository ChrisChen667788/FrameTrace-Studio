"""361–370. Process analysis on pseudonymous records only."""

from collections import Counter, defaultdict, deque
from itertools import combinations, pairwise

from ..production_lab.delivery_common import codes, integer, need, rows, seq
from .base import Task
from .ops_common import export, identifier, unique


def conformance(d):
    steps = codes(d["required"], 2, 50)
    table = []
    for r in rows(d["traces"], "id events", "id", maximum=200):
        events = [identifier(v) for v in seq(r["events"], 0, 100)]
        positions = {v: events.index(v) for v in set(events)}
        missing = [s for s in steps if s not in positions]
        order = [positions[s] for s in steps if s in positions]
        table.append(
            {
                "id": r["id"],
                "missing": " ".join(missing),
                "out_of_order": order != sorted(order),
                "repeats": len(events) - len(positions),
                "extra": " ".join(sorted(set(events) - set(steps))),
            }
        )
    review = [
        v["id"]
        for v in table
        if v["missing"] or v["out_of_order"] or v["repeats"] or v["extra"]
    ]
    return export(
        "path-review",
        f"{len(review)} 条路径需核对缺步、返工或次序",
        {"review": review, "traces": table},
        "id missing out_of_order repeats extra",
        table,
    )


def wait_times(d):
    totals = defaultdict(lambda: [0, 0, 0])
    last = {}
    for r in rows(d["events"], "id case station enter start finish", "id"):
        key = identifier(r["case"])
        enter = integer(r["enter"], last.get(key, 0))
        start = integer(r["start"], enter)
        finish = integer(r["finish"], start)
        last[key] = finish
        group = totals[identifier(r["station"])]
        group[0] += 1
        group[1] += start - enter
        group[2] += finish - start
    table = [
        {
            "station": k,
            "n": n,
            "wait_minutes": w,
            "work_minutes": t,
            "mean_wait": round(w / n, 2),
        }
        for k, (n, w, t) in totals.items()
    ]
    table.sort(key=lambda r: (-r["wait_minutes"], r["station"]))
    return export(
        "station-waits",
        f"累计排队 {sum(v[1] for v in totals.values())} 分钟",
        {"stations": table},
        "station n wait_minutes work_minutes mean_wait",
        table,
    )


def incompatible(d):
    left, right = codes(d["roles"], 2, 2)
    grants = rows(d["grants"], "id person scope role start end", "id", maximum=100)
    for r in grants:
        identifier(r["person"])
        identifier(r["scope"])
        need(r["role"] in (left, right), "只接受本次互斥岗位")
        integer(r["end"], integer(r["start"]) + 1)
    table = []
    for a, b in combinations(grants, 2):
        if (
            a["person"] != b["person"]
            or a["scope"] != b["scope"]
            or a["role"] == b["role"]
        ):
            continue
        lo, hi = max(a["start"], b["start"]), min(a["end"], b["end"])
        if lo < hi:
            table.append({"first": a["id"], "second": b["id"], "start": lo, "end": hi})
    return export(
        "role-collisions",
        f"发现 {len(table)} 对同时有效的互斥授权",
        {"overlaps": table},
        "first second start end",
        table,
    )


def journals(d):
    totals = defaultdict(lambda: [0, 0])
    for r in rows(d["lines"], "id voucher unit side minor", "id"):
        need(r["side"] in ("debit", "credit"), "方向须为 debit 或 credit")
        totals[identifier(r["voucher"]), identifier(r["unit"])][
            int(r["side"] == "credit")
        ] += integer(r["minor"], 1)
    table = [
        {"voucher": v, "unit": u, "debit": a, "credit": b, "delta": a - b}
        for (v, u), (a, b) in totals.items()
    ]
    unbalanced = sum(row["delta"] != 0 for row in table)
    return export(
        "unit-balance",
        f"{unbalanced} 组借贷金额不平",
        {"unbalanced": unbalanced, "groups": table},
        "voucher unit debit credit delta",
        table,
        warnings=["仅复算填写的整数金额。未写账。"],
    )


def matching(d):
    totals = defaultdict(lambda: [0, 0, 0])
    for index, key in enumerate(("ordered", "received", "invoiced")):
        for r in rows(d[key], "id order item qty", "id", minimum=int(not index)):
            totals[identifier(r["order"]), identifier(r["item"])][index] += integer(
                r["qty"], 1
            )
    table = [
        {
            "order": k,
            "item": i,
            "ordered": a,
            "received": b,
            "invoiced": c,
            "open_qty": a - b,
            "excess_billed": c - b,
        }
        for (k, i), (a, b, c) in totals.items()
    ]
    review = sum(r["open_qty"] != 0 or r["excess_billed"] != 0 for r in table)
    return export(
        "quantity-match",
        f"订单、收货、开票有 {review} 组数量差异",
        {"review": review, "items": table},
        "order item ordered received invoiced open_qty excess_billed",
        table,
    )


def fifo(d):
    lots = defaultdict(deque)
    seen = set()
    for r in rows(d["lots"], "id item arrived qty held", "id"):
        item = identifier(r["item"])
        at = integer(r["arrived"])
        unique(seen, (item, at))
        qty = integer(r["qty"], 1)
        lots[item].append([at, r["id"], qty - integer(r["held"], 0, qty)])
    for k in lots:
        lots[k] = deque(sorted(lots[k]))
    table = []
    for r in rows(d["requests"], "id item qty", "id"):
        stock = lots[identifier(r["item"])]
        qty = integer(r["qty"], 1)
        while qty and stock:
            first = stock[0]
            take = min(qty, first[2])
            if take:
                table.append(
                    {"request": r["id"], "lot": first[1], "qty": take, "short": 0}
                )
            qty -= take
            first[2] -= take
            if not first[2]:
                stock.popleft()
        if qty:
            table.append({"request": r["id"], "lot": None, "qty": 0, "short": qty})
    shortage = sum(r["short"] for r in table)
    return export(
        "pick-plan",
        f"按先入先出试排，缺料 {shortage} 件",
        {"shortage": shortage, "allocations": table},
        "request lot qty short",
        table,
        warnings=["未预占或移动库存。"],
    )


def clock(d):
    shifts = rows(d["shifts"], "start end")
    last = 0
    for r in shifts:
        last = integer(r["end"], integer(r["start"], last) + 1)
    table = []
    for r in rows(d["cases"], "id open close limit", "id"):
        a = integer(r["open"])
        b = integer(r["close"], a)
        target = integer(r["limit"], 1)
        remaining = target
        deadline = None
        for s in shifts:
            start = max(a, s["start"])
            capacity = max(0, s["end"] - start)
            if capacity >= remaining:
                deadline = start + remaining
                break
            remaining -= capacity
        elapsed = sum(max(0, min(b, s["end"]) - max(a, s["start"])) for s in shifts)
        table.append(
            {
                "id": r["id"],
                "elapsed": elapsed,
                "off_shift": b - a - elapsed,
                "over": max(0, elapsed - target),
                "deadline": deadline,
            }
        )
    return export(
        "shift-clock",
        f"按班次核算 {len(table)} 笔在岗时长",
        {"cases": table},
        "id elapsed off_shift over deadline",
        table,
        warnings=["未列时段视为休息。班表不足时到期时间为空。"],
    )


def bands(d):
    limit = integer(d["limit"], 1)
    edges = {0, limit}
    rules = rows(d["rules"], "id lo hi", "id", maximum=80)
    for r in rules:
        lo = integer(r["lo"], 0, limit - 1)
        hi = integer(r["hi"], lo + 1, limit)
        edges.update((lo, hi))
    table = []
    boundaries = sorted(edges)
    for lo, hi in pairwise(boundaries):
        hits = [r["id"] for r in rules if r["lo"] <= lo < r["hi"]]
        state = "gap" if not hits else ("overlap" if len(hits) > 1 else "single")
        table.append({"lo": lo, "hi": hi, "state": state, "rules": " ".join(hits)})
    return export(
        "rule-bands",
        f"{sum(r['state'] != 'single' for r in table)} 段金额无唯一规则",
        {"bands": table},
        "lo hi state rules",
        table,
    )


def rare_groups(d):
    k = integer(d["k"], 2, 500)
    items = rows(d["cases"], "id region role bucket", "id")
    groups = [
        tuple(identifier(r[key]) for key in ("region", "role", "bucket")) for r in items
    ]
    counts = Counter(groups)
    table = [
        {"row": i, "size": counts[group]}
        for i, group in enumerate(groups, 1)
        if counts[group] < k
    ]
    return export(
        "small-cells",
        f"{len(table)} 条记录所在分组少于 {k} 条",
        {"k": k, "groups": len(counts), "review": table},
        "row size",
        table,
        warnings=["仅标记小分组，不保证匿名。报告只给行号和组大小。"],
    )


def reach(graph, roots):
    seen = set(roots)
    queue = list(roots)
    while queue:
        for nxt in graph[queue.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                queue.append(nxt)
    return seen


def stranded(d):
    nodes = codes(d["nodes"], 2)
    start = identifier(d["start"])
    ends = codes(d["ends"])
    need(
        start in nodes and start not in ends and set(ends) <= set(nodes),
        "流程起止节点不合法",
    )
    graph = defaultdict(set)
    back = defaultdict(set)
    for r in rows(d["edges"], "source target"):
        a, b = r["source"], r["target"]
        need(a in nodes and b in nodes and a not in ends, "未知节点或终点仍有后续步骤")
        unique(graph[a], b)
        back[b].add(a)
    active = reach(graph, [start])
    exits = reach(back, ends)
    table = [
        {"node": k, "reachable": k in active, "can_finish": k in exits} for k in nodes
    ]
    return export(
        "process-escape",
        f"{len(active - exits)} 个可进入的节点没有完结路径",
        {
            "trapped": sorted(active - exits),
            "unreachable": sorted(set(nodes) - active),
            "nodes": table,
        },
        "node reachable can_finish",
        table,
    )


def features():
    return [
        Task(
            361,
            "标准路径偏差",
            "对照必经次序，按首次出现查错序并另列返工和附加步骤。",
            {
                "required": ("标准路径", ["intake", "check", "close"]),
                "traces": (
                    "实际节点序列",
                    [{"id": "C1", "events": ["intake", "intake", "close"]}],
                ),
            },
            conformance,
            "示例漏 check 且返工一次。",
            "标准路径不得重名。",
        ),
        Task(
            362,
            "工位等待拆分",
            "从串行工单的到站、开工和结束时刻分离排队与作业时间。",
            {
                "events": (
                    "按工单时序，单位分钟",
                    [
                        {
                            "id": "E1",
                            "case": "C1",
                            "station": "X",
                            "enter": 0,
                            "start": 6,
                            "finish": 10,
                        },
                        {
                            "id": "E2",
                            "case": "C1",
                            "station": "Y",
                            "enter": 10,
                            "start": 12,
                            "finish": 15,
                        },
                    ],
                )
            },
            wait_times,
            "按工位累计等待降序列出。",
            "同一工单的时段交叠拒绝。",
        ),
        Task(
            363,
            "临时授权交叠",
            "定位同一人员在相同业务范围内兼有互斥岗位的时段。",
            {
                "roles": ("互斥岗位", ["entry", "review"]),
                "grants": (
                    "授权区间，结束分钟不含",
                    [
                        {
                            "id": "G1",
                            "person": "P1",
                            "scope": "X",
                            "role": "entry",
                            "start": 0,
                            "end": 40,
                        },
                        {
                            "id": "G2",
                            "person": "P1",
                            "scope": "X",
                            "role": "review",
                            "start": 30,
                            "end": 60,
                        },
                    ],
                ),
            },
            incompatible,
            "交集为第 30 至 40 分钟。",
            "零时长授权拒绝。",
        ),
        Task(
            364,
            "分币种借贷试算",
            "按凭证和计价单位独立复核借贷差，防止跨币种抵销。",
            {
                "lines": (
                    "模拟分录与最小货币单位",
                    [
                        {
                            "id": "L1",
                            "voucher": "V1",
                            "unit": "CNY",
                            "side": "debit",
                            "minor": 500,
                        },
                        {
                            "id": "L2",
                            "voucher": "V1",
                            "unit": "CNY",
                            "side": "credit",
                            "minor": 490,
                        },
                    ],
                )
            },
            journals,
            "借减贷为 10 个最小单位。",
            "非正整数金额拒绝。",
        ),
        Task(
            365,
            "订单收货开票勾稽",
            "按订单和物料汇总拆单，复算未收数量和开票相对实收差。",
            {
                "ordered": (
                    "订单行",
                    [{"id": "A", "order": "O1", "item": "I1", "qty": 10}],
                ),
                "received": (
                    "收货行",
                    [
                        {"id": "B", "order": "O1", "item": "I1", "qty": 4},
                        {"id": "C", "order": "O1", "item": "I1", "qty": 3},
                    ],
                ),
                "invoiced": (
                    "票据行",
                    [{"id": "D", "order": "O1", "item": "I1", "qty": 8}],
                ),
            },
            matching,
            "示例未收 3 件，多开 1 件，孤立行单列。",
            "同表行号复用拒绝。",
        ),
        Task(
            366,
            "保留库存领料试排",
            "按请求顺序从最早到货的可用批次分配，保留锁定量。",
            {
                "lots": (
                    "在库批次与到货序号",
                    [
                        {"id": "B1", "item": "I1", "arrived": 1, "qty": 5, "held": 2},
                        {"id": "B2", "item": "I1", "arrived": 2, "qty": 4, "held": 0},
                    ],
                ),
                "requests": ("申请顺序", [{"id": "R1", "item": "I1", "qty": 9}]),
            },
            fifo,
            "先取 3 件再取 4 件，缺 2 件。",
            "锁定量超库存或同物料到货序号重复拒绝。",
        ),
        Task(
            367,
            "跨班次时限复核",
            "扣除班外时间，计算每笔工单消耗的工作分钟和到期时刻。",
            {
                "shifts": (
                    "从同一原点计时的工作区间",
                    [{"start": 0, "end": 60}, {"start": 90, "end": 180}],
                ),
                "cases": (
                    "开单、结单和限时分钟",
                    [{"id": "C1", "open": 40, "close": 120, "limit": 40}],
                ),
            },
            clock,
            "示例工作 50 分钟，超时 10 分钟。",
            "班次交叠或倒序拒绝。",
        ),
        Task(
            368,
            "金额规则空档",
            "沿金额边界切段，找出漏配或同时命中多条规则的区间。",
            {
                "limit": ("检查上界，分，不含", 1000),
                "rules": (
                    "每条规则下含上不含",
                    [
                        {"id": "R1", "lo": 0, "hi": 400},
                        {"id": "R2", "lo": 300, "hi": 900},
                    ],
                ),
            },
            bands,
            "示例 300 至 400 重叠，900 起缺规则。",
            "规则越界或空段拒绝。",
        ),
        Task(
            369,
            "小分组识别风险",
            "按区域、岗位和区间代号组合筛查低频记录。",
            {
                "k": ("最小分组人数", 2),
                "cases": (
                    "一人一行的脱敏代号",
                    [
                        {"id": "P1", "region": "R", "role": "X", "bucket": "B1"},
                        {"id": "P2", "region": "R", "role": "X", "bucket": "B1"},
                        {"id": "P3", "region": "R", "role": "Y", "bucket": "B1"},
                    ],
                ),
            },
            rare_groups,
            "仅标出第 3 行及所在组大小。",
            "人员代号重复拒绝。",
        ),
        Task(
            370,
            "业务死路定位",
            "从起点正向、从终点反向遍历，区分孤立节点和不可完结的循环。",
            {
                "nodes": ("节点", ["A", "B", "C", "D"]),
                "start": ("起点", "A"),
                "ends": ("终点", ["C"]),
                "edges": (
                    "流转边",
                    [
                        {"source": "A", "target": "B"},
                        {"source": "A", "target": "C"},
                        {"source": "B", "target": "B"},
                    ],
                ),
            },
            stranded,
            "B 可进不可出，D 不可达。",
            "终点继续流转或重复边拒绝。",
        ),
    ]
