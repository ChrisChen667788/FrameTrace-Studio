"""501–510. Analyze supplied extracts, retrieval lists and timestamped runs offline."""

import itertools
import math
from collections import Counter

from ..production_lab.delivery_common import (
    code,
    codes,
    flag,
    integer,
    need,
    rows,
    seq,
    text,
)
from ..production_plus.ops_common import ratio
from .base import Task
from .ops_table import amount, positive, table


def verify_spans(d):
    sources = {
        r["id"]: text(r["body"], 50000) for r in rows(d["sources"], "id body", "id")
    }
    data = []
    for r in rows(d["spans"], "id source start stop quote", "id"):
        ref = code(r["source"])
        a = amount(r["start"])
        b = integer(r["stop"], a + 1, 50000)
        quote = text(r["quote"], 4000)
        if ref not in sources:
            verdict = "missing"
        elif b > len(sources[ref]):
            verdict = "range"
        elif sources[ref][a:b] != quote:
            verdict = "changed"
        else:
            verdict = "exact"
        data.append((r["id"], ref, a, b, verdict))
    matched = sum(r[-1] == "exact" for r in data)
    return table(
        "citation-spans",
        f"{matched} 处逐字相同，{len(data) - matched} 处待复核",
        "id source start stop verdict",
        data,
        matched=matched,
        failed=len(data) - matched,
        warnings=[
            "索引从 0 起，右端不含，按 Unicode 码位计算。字符一致性不证明语义正确。"
        ],
    )


def gain(d):
    at = integer(d["k"], 1, 500)
    values = []
    for r in rows(d["queries"], "id grades ranked", "id"):
        grades = {
            g["doc"]: integer(g["value"], 0, 4)
            for g in rows(r["grades"], "doc value", "doc")
        }
        order = codes(r["ranked"], 0)[:at]

        def score(nums):
            return sum((2**v - 1) / math.log2(j + 2) for j, v in enumerate(nums))

        ideal = score(sorted(grades.values(), reverse=True)[:at])
        actual = score([grades.get(k, 0) for k in order])
        values.append((r["id"], len(set(order) - grades.keys()), ratio(actual, ideal)))
    valid = [r[-1] for r in values if r[-1] is not None]
    return table(
        "ranked-relevance",
        f"{len(valid)} 题可计算 nDCG@{at}",
        "query unjudged ndcg",
        values,
        mean_ndcg=ratio(sum(valid), len(valid)),
        undefined=len(values) - len(valid),
        warnings=["未标注文档按 0 计，理想得分为零的题不参与均值。"],
    )


def checklist(d):
    required = set(codes(d["evidence"]))
    seen = set()
    out = []
    for r in rows(d["steps"], "turn refs", "turn"):
        keys = set(codes(r["refs"], 0))
        added = (keys & required) - seen
        seen.update(added)
        out.append(
            (
                r["turn"],
                len(added),
                len(seen),
                len(required - seen),
                " ".join(sorted(keys - required)),
            )
        )
    return table(
        "evidence-curve",
        f"累计覆盖 {len(seen)}/{len(required)} 个指定证据",
        "turn new cumulative left unexpected",
        out,
        unseen=sorted(required - seen),
        first_complete=next((r[0] for r in out if not r[3]), None),
    )


def versions(d):
    current = {}
    for row in rows(d["sources"], "group revision active", "revision"):
        group = code(row["group"])
        if flag(row["active"]):
            need(group not in current, "一个知识条目不能指定多个当前版本")
            current[group] = row["revision"]
    out = []
    for r in rows(d["references"], "id group revision", "id"):
        group = code(r["group"])
        expected = current.get(group)
        given = code(r["revision"])
        state = (
            "unknown"
            if not expected
            else ("current" if given == expected else "replace")
        )
        out.append((r["id"], group, given, expected, state))
    return table(
        "document-freshness",
        f"待查引文 {sum(r[-1] != 'current' for r in out)} 条",
        "quote group cited expected state",
        out,
        stale=sum(r[-1] == "replace" for r in out),
        unknown=sum(r[-1] == "unknown" for r in out),
    )


def churn(d):
    out = []
    for r in rows(d["cases"], "id before after", "id"):
        before = codes(r["before"], 0)
        after = codes(r["after"], 0)
        pos = {v: i for i, v in enumerate(before)}
        moved = [abs(i - pos[v]) for i, v in enumerate(after) if v in pos]
        new = set(after) - set(before)
        lost = set(before) - set(after)
        out.append(
            (
                r["id"],
                len(moved),
                max(moved, default=None),
                " ".join(sorted(new)),
                " ".join(sorted(lost)),
                ratio(len(moved), len(pos) + len(new)),
            )
        )
    return table(
        "result-turnover",
        f"比对 {len(out)} 组召回集合与位次",
        "id retained max_shift added dropped jaccard",
        out,
        unchanged=sum(bool(x[1]) and x[2] == 0 and not x[3] and not x[4] for x in out),
    )


def context(d):
    left = positive(d["window"]) - amount(d["fixed"]) - amount(d["reserve"])
    need(left >= 0, "固定输入与预留输出已超过窗口")
    out = []
    blocks = rows(d["chunks"], "id tokens required", "id")
    must = sum(positive(c["tokens"]) for c in blocks if flag(c["required"]))
    need(must <= left, "必选资料放不下，请降低固定开销或更换窗口")
    remaining = left - must
    for r in blocks:
        n = positive(r["tokens"])
        keep = r["required"] or n <= remaining
        if keep and not r["required"]:
            remaining -= n
        out.append((r["id"], n, r["required"], keep))
    return table(
        "context-packing",
        f"保留 {sum(x[-1] for x in out)} 块，剩余 {remaining} token",
        "chunk tokens required keep",
        out,
        unused=remaining,
        selected=[r[0] for r in out if r[3]],
        warnings=["输入为已测 token 数，必选优先，可选按原序整块装入。"],
    )


def consistency(d):
    out = []
    for r in rows(d["runs"], "id answers", "id"):
        counts = Counter(code(v) for v in seq(r["answers"], 2, 100))
        n = sum(counts.values())
        equal = sum(v * (v - 1) for v in counts.values())
        modal = sorted(k for k, v in counts.items() if v == max(counts.values()))
        out.append(
            (r["id"], n, len(counts), ratio(equal, n * (n - 1)), " ".join(modal))
        )
    return table(
        "repeat-agreement",
        f"{sum(r[2] > 1 for r in out)} 道题出现多种答案",
        "id trials distinct pair_agreement modes",
        out,
        consistent=sum(r[2] == 1 for r in out),
        warnings=["以离散选项或审核后的答案编号为准。一致性不能证明正确。"],
    )


def prefix(d):
    window = positive(d["ttl"])
    cache = {}
    out = []
    clock = -1
    for r in rows(d["events"], "id second tenant prefix tokens", "id"):
        t = amount(r["second"])
        need(t >= clock, "请按请求时刻排序")
        clock = t
        key = (code(r["tenant"]), code(r["prefix"]))
        tokens = positive(r["tokens"])
        if key in cache:
            need(cache[key][0] == tokens, "同一租户下同一前缀的长度冲突")
        saved = tokens if key in cache and t < cache[key][1] else 0
        cache[key] = (tokens, t + window)
        out.append((r["id"], tokens, saved, tokens - saved, t + window))
    return table(
        "prefix-window",
        f"滑动有效期假设下复用 {sum(r[2] for r in out)} token",
        "id prefix_tokens reused uncached expires",
        out,
        hits=sum(r[2] > 0 for r in out),
        reused=sum(r[2] for r in out),
        warnings=["按租户隔离，每次命中续期。未测模型缓存或账单。"],
    )


def stalls(d):
    threshold = positive(d["threshold_ms"])
    out = []
    for r in rows(d["events"], "id request chunks end", "id"):
        start = amount(r["request"])
        finish = integer(r["end"], start, 10**8)
        times = [integer(t, start, finish) for t in seq(r["chunks"])]
        gaps = [b - a for a, b in itertools.pairwise(times)]
        need(all(t >= 0 for t in gaps), "回复片段时刻倒序")
        out.append(
            (
                r["id"],
                times[0] - start,
                finish - times[-1],
                max(gaps, default=None),
                sum(v > threshold for v in gaps),
                sum(max(v - threshold, 0) for v in gaps),
            )
        )
    return table(
        "stream-pauses",
        f"片段间长停顿 {sum(r[4] for r in out)} 次",
        "id first_ms tail_ms longest_gap_ms stalls excess_ms",
        out,
        excess_ms=sum(r[-1] for r in out),
    )


def refusal(d):
    out = []
    counts = Counter()
    for r in rows(d["items"], "id supported answer", "id"):
        support = flag(r["supported"])
        gave = flag(r["answer"])
        status = (
            ("covered" if support else "unsupported")
            if gave
            else ("missed" if support else "deferred")
        )
        counts[status] += 1
        out.append((r["id"], support, gave, status))
    return table(
        "answer-boundary",
        f"{counts['unsupported']} 次无依据作答，{counts['missed']} 次有依据未答",
        "id supported answered status",
        out,
        unsupported=counts["unsupported"],
        missed=counts["missed"],
        risk=ratio(counts["unsupported"], sum(x[2] for x in out)),
        response=ratio(sum(x[2] for x in out), len(out)),
    )


def features():
    return [
        Task(
            501,
            "逐字引证复查",
            "按原件编号和码位区间逐字复核引用，区分缺源、越界及变更。",
            {
                "sources": (
                    "原文编号与正文",
                    [{"id": "M", "body": "输入量为40吨，按干基计。"}],
                ),
                "spans": (
                    "引文与左闭右开位置",
                    [
                        {
                            "id": "C1",
                            "source": "M",
                            "start": 4,
                            "stop": 7,
                            "quote": "40吨",
                        },
                        {
                            "id": "C2",
                            "source": "M",
                            "start": 0,
                            "stop": 3,
                            "quote": "给矿量",
                        },
                    ],
                ),
            },
            verify_spans,
            "逐字吻合和待复核各 1 处。",
            "空引文、反向区间拒绝。",
        ),
        Task(
            502,
            "分级检索增益",
            "对人工分级相关度做折损累计增益归一化。",
            {
                "k": ("截取前 K 条", 2),
                "queries": (
                    "分级值 0–4 与召回序列",
                    [
                        {
                            "id": "Q1",
                            "grades": [
                                {"doc": "X", "value": 3},
                                {"doc": "Y", "value": 1},
                            ],
                            "ranked": ["Y", "X"],
                        }
                    ],
                ),
            },
            gain,
            "低相关项在前使示例得分低于 1。",
            "重复文档或越界等级拒绝。",
        ),
        Task(
            503,
            "多轮证据覆盖曲线",
            "逐轮累计新引证，单列清单外资料及首次完成轮次。",
            {
                "evidence": ("应出现的资料编号", ["R1", "R2"]),
                "steps": (
                    "按顺序填写每轮资料",
                    [
                        {"turn": "T1", "refs": ["R1", "R3"]},
                        {"turn": "T2", "refs": ["R1", "R2"]},
                    ],
                ),
            },
            checklist,
            "T2 首次完整，R3 不计入。",
            "要求清单重复拒绝。",
        ),
        Task(
            504,
            "引文现用版本检查",
            "逐条比对知识条目正在使用的修订号，分离未知来源。",
            {
                "sources": (
                    "条目和现用标志",
                    [{"group": "G", "revision": "V2", "active": True}],
                ),
                "references": (
                    "引用条目与修订号",
                    [{"id": "R1", "group": "G", "revision": "V1"}],
                ),
            },
            versions,
            "V1 提示改查 V2。",
            "同条目多个现用版本拒绝。",
        ),
        Task(
            505,
            "检索结果换位",
            "计算共同项的最大名次变化、替换集合与重合率。",
            {
                "cases": (
                    "检索结果前后顺序",
                    [{"id": "Q", "before": ["A", "B", "C"], "after": ["B", "A", "D"]}],
                )
            },
            churn,
            "示例保留 2 项，重合率 0.5。",
            "单侧重复编号拒绝。",
        ),
        Task(
            506,
            "上下文整段装入",
            "保留指定原件与输出预算，按原序容纳可选整段。",
            {
                "window": ("窗口 token", 1000),
                "fixed": ("任务固定开销", 100),
                "reserve": ("输出预留", 200),
                "chunks": (
                    "段长及必选标记",
                    [
                        {"id": "A", "tokens": 500, "required": False},
                        {"id": "B", "tokens": 300, "required": True},
                        {"id": "C", "tokens": 250, "required": False},
                    ],
                ),
            },
            context,
            "保留 B 与 C，还剩 150 token。",
            "必选预算不足拒绝。",
        ),
        Task(
            507,
            "重复推理答案一致率",
            "按同题多次回答的所有无序对统计答案一致比例及众数。",
            {"runs": ("每题的重复答案标识", [{"id": "Q", "answers": ["A", "B", "A"]}])},
            consistency,
            "三对中一对一致。",
            "少于两次试验拒绝。",
        ),
        Task(
            508,
            "租户内前缀复用窗口",
            "按请求时间模拟独立租户的前缀复用与过期。",
            {
                "ttl": ("续期秒数", 30),
                "events": (
                    "按秒排序的前缀访问",
                    [
                        {"id": k, "tenant": a, "prefix": "P", "tokens": 90, "second": s}
                        for k, a, s in [
                            ("R1", "T1", 0),
                            ("R2", "T2", 5),
                            ("R3", "T1", 20),
                            ("R4", "T1", 50),
                        ]
                    ],
                ),
            },
            prefix,
            "第 3 次复用，恰好过期的第 4 次不复用。",
            "时间倒序、同键长度变化拒绝。",
        ),
        Task(
            509,
            "流式回答卡顿拆分",
            "区分首段等待、片段间长停顿与收尾延迟。",
            {
                "threshold_ms": ("长停顿阈值 ms", 300),
                "events": (
                    "请求、各片段和结束时刻 ms",
                    [
                        {
                            "id": "M",
                            "request": 100,
                            "chunks": [180, 200, 650, 720],
                            "end": 790,
                        }
                    ],
                ),
            },
            stalls,
            "首段等待 80 ms，长停顿超出 150 ms。",
            "片段不在区间内拒绝。",
        ),
        Task(
            510,
            "依据不足作答分析",
            "按人工标记的依据是否充足与实际是否作答复核漏答和无依据回答。",
            {
                "items": (
                    "有据、已答两个布尔标记",
                    [
                        {"id": "Q1", "supported": False, "answer": True},
                        {"id": "Q2", "supported": True, "answer": False},
                    ],
                )
            },
            refusal,
            "无据作答和有据漏答分别为 1。",
            "非布尔标记拒绝。",
        ),
    ]
