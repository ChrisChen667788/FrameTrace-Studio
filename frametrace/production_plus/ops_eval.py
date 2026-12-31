"""351–360. Evaluation diagnostics for data films. No inference or training."""

import math
import unicodedata
from collections import Counter, defaultdict

from ..production_lab.delivery_common import (
    codes,
    digest,
    flag,
    integer,
    need,
    number,
    rows,
    text,
)
from .base import Task
from .ops_common import export, identifier, ratio


def transitions(d):
    counts = dict.fromkeys(("gain", "loss", "both_hit", "both_miss", "incomplete"), 0)
    table = []
    for r in rows(d["pairs"], "id before after", "id"):
        a, b = r["before"], r["after"]
        for v in (a, b):
            if v is not None:
                flag(v)
        if None in (a, b):
            label = "incomplete"
        elif a == b:
            label = "both_hit" if a else "both_miss"
        else:
            label = "gain" if b else "loss"
        counts[label] += 1
        table.append({"id": r["id"], "change": label})
    n = len(table) - counts["incomplete"]
    return export(
        "paired-outcomes",
        f"有效配对 {n} 道，新增答对 {counts['gain']} 道，退步 {counts['loss']} 道",
        {
            "counts": counts,
            "paired": n,
            "delta": ratio(counts["gain"] - counts["loss"], n),
            "items": table,
        },
        "id change",
        table,
    )


def split_check(d):
    groups = defaultdict(lambda: {"train": [], "test": []})
    for r in rows(d["items"], "id split question", "id"):
        need(r["split"] in ("train", "test"), "只接受 train 和 test")
        normalized = " ".join(
            unicodedata.normalize("NFKC", text(r["question"], 4000)).casefold().split()
        )
        need(bool(normalized), "题面为空")
        groups[digest(normalized.encode())][r["split"]].append(r["id"])
    need(
        all(any(v[k] for v in groups.values()) for k in ("train", "test")),
        "训练集和测试集均需非空",
    )
    overlap = [
        {"fingerprint": h, "train": " ".join(v["train"]), "test": " ".join(v["test"])}
        for h, v in groups.items()
        if v["train"] and v["test"]
    ]
    suspect = [s for v in groups.values() if v["train"] for s in v["test"]]
    return export(
        "split-overlap",
        f"{len(suspect)} 道测试题与训练题规范化后相同",
        {"matches": overlap, "review": suspect},
        "fingerprint train test",
        overlap,
        warnings=["仅筛查规范化文字重复，仍须复核语义和题目来源。"],
    )


def retrieval(d):
    k = integer(d["k"], 1, 500)
    table = []
    reciprocal = recalls = 0
    for r in rows(d["queries"], "id gold ranked", "id"):
        gold = set(codes(r["gold"]))
        ranked = codes(r["ranked"], 0)[:k]
        hits = [i for i, doc in enumerate(ranked, 1) if doc in gold]
        first = hits[0] if hits else None
        reciprocal += 1 / first if first else 0
        recalls += len(hits) / len(gold)
        table.append(
            {
                "id": r["id"],
                "first": first,
                "hits": len(hits),
                "gold": len(gold),
                "missed": " ".join(sorted(gold - set(ranked))),
            }
        )
    return export(
        "retrieval-cutoff",
        f"复核 {len(table)} 条查询的前 {k} 个结果",
        {
            "k": k,
            "macro_recall": ratio(recalls, len(table)),
            "mrr": ratio(reciprocal, len(table)),
            "queries": table,
        },
        "id first hits gold missed",
        table,
    )


def confusion(d):
    labels = codes(d["labels"], 2, 50)
    counts = Counter()
    for r in rows(d["cases"], "id truth prediction", "id", maximum=3000):
        a, b = r["truth"], r["prediction"]
        need(a in labels and b in labels, "类别未登记")
        counts[a, b] += 1
    matrix = [[counts[a, b] for b in labels] for a in labels]
    table = []
    for i, key in enumerate(labels):
        tp = matrix[i][i]
        actual = sum(matrix[i])
        predicted = sum(row[i] for row in matrix)
        table.append(
            {
                "label": key,
                "actual": actual,
                "predicted": predicted,
                "precision": ratio(tp, predicted),
                "recall": ratio(tp, actual),
                "f1": ratio(2 * tp, actual + predicted),
            }
        )
    errors = sum(v for (a, b), v in counts.items() if a != b)
    return export(
        "confusion",
        f"误分 {errors} 项，行是真值，列是预测",
        {"labels": labels, "matrix": matrix, "classes": table},
        "label actual predicted precision recall f1",
        table,
    )


def calibration(d):
    size = integer(d["bins"], 2, 20)
    buckets = [[0, 0, 0] for _ in range(size)]
    squared = 0
    for r in rows(d["records"], "id permille hit", "id", maximum=5000):
        p = integer(r["permille"], 0, 1000)
        hit = int(flag(r["hit"]))
        b = buckets[min(p * size // 1000, size - 1)]
        b[0] += 1
        b[1] += p
        b[2] += hit
        squared += (1000 * hit - p) ** 2
    total = len(d["records"])
    table = [
        {
            "start": i / size,
            "end": (i + 1) / size,
            "n": n,
            "confidence": ratio(p, n * 1000),
            "observed": ratio(h, n),
        }
        for i, (n, p, h) in enumerate(buckets)
    ]
    ece = sum(abs(p - 1000 * h) for _, p, h in buckets)
    return export(
        "calibration",
        f"{total} 条预测分 {size} 桶复核",
        {
            "brier": ratio(squared, total * 10**6),
            "ece": ratio(ece, total * 1000),
            "bins": table,
        },
        "start end n confidence observed",
        table,
    )


def composition(d):
    groups = rows(d["segments"], "id n0 hits0 n1 hits1", "id", minimum=2)
    for r in groups:
        for i in ("0", "1"):
            integer(r["hits" + i], 0, integer(r["n" + i], 1, 10**8))
    n0, n1 = [sum(r[k] for r in groups) for k in ("n0", "n1")]
    table = []
    overall0 = overall1 = fixed = 0
    for r in groups:
        a, b = r["hits0"] / r["n0"], r["hits1"] / r["n1"]
        p, q = r["n0"] / n0, r["n1"] / n1
        overall0 += a * p
        overall1 += b * q
        fixed += b * p
        table.append(
            {
                "id": r["id"],
                "within_pp": round(100 * p * (b - a), 8),
                "mix_pp": round(100 * b * (q - p), 8),
            }
        )
    return export(
        "mix-effect",
        "按基期占比固定各组权重，拆解组内变化和样本结构变化",
        {
            "baseline": round(overall0, 8),
            "current": round(overall1, 8),
            "fixed_mix": round(fixed, 8),
            "within_pp": round((fixed - overall0) * 100, 8),
            "mix_pp": round((overall1 - fixed) * 100, 8),
            "segments": table,
        },
        "id within_pp mix_pp",
        table,
    )


def frontier(d):
    models = rows(
        d["models"], "id benchmark quality latency_ms memory_mib", "id", minimum=2
    )
    scores = {}
    for r in models:
        need(identifier(r["benchmark"]) == models[0]["benchmark"], "评测批次不一致")
        scores[r["id"]] = (
            -number(r["quality"], 0, 100),
            number(r["latency_ms"], 0.0001, 10**8),
            integer(r["memory_mib"], 1),
        )
    table = []
    for name, s in scores.items():
        dominates = [
            k for k, t in scores.items() if t != s and all(a <= b for a, b in zip(t, s))
        ]
        table.append({"id": name, "dominated_by": " ".join(dominates)})
    best = [r["id"] for r in table if not r["dominated_by"]]
    return export(
        "efficiency-frontier",
        f"{len(best)} 个配置位于质量、延迟和显存的帕累托前沿",
        {"frontier": best, "models": table},
        "id dominated_by",
        table,
    )


def intervals(d):
    table = []
    z = 1.959963984540054
    for r in rows(d["samples"], "id hits n", "id"):
        n = integer(r["n"], 1, 10**8)
        p = integer(r["hits"], 0, n) / n
        center = p + z * z / (2 * n)
        width = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
        norm = 1 + z * z / n
        table.append(
            {
                "id": r["id"],
                "n": n,
                "rate": round(p, 10),
                "low": round(max(0, (center - width) / norm), 10),
                "high": round(min(1, (center + width) / norm), 10),
            }
        )
    return export(
        "wilson-bars",
        f"生成 {len(table)} 组 95% Wilson 区间误差线",
        {"bars": table},
        "id n rate low high",
        table,
        warnings=["适用于独立二项样本。区间本身不证明组间差异显著。"],
    )


def bars(d):
    floor = number(d["floor"])
    ceiling = number(d["ceiling"])
    need(floor < ceiling, "纵轴上限须大于下限")
    height = integer(d["height"], 1, 16384)
    table = []
    for r in rows(d["values"], "id value", "id", minimum=2):
        v = number(r["value"])
        need(floor <= v <= ceiling, "柱值超出图轴")
        table.append(
            {
                "id": r["id"],
                "value": r["value"],
                "top_px": round(float(height * (ceiling - v) / (ceiling - floor)), 4),
            }
        )
    zero = round(float(height * ceiling / (ceiling - floor)), 4)
    cut = not floor <= 0 <= ceiling
    return export(
        "axis-audit",
        "柱状图零点在画外，建议重设坐标轴" if cut else "零点位于画幅内",
        {
            "zero_px": zero,
            "truncated": cut,
            "suggested": [min(0, d["floor"]), max(0, d["ceiling"])],
            "points": table,
        },
        "id value top_px",
        table,
        warnings=["截断轴会改变柱长对应的比例。"] if cut else [],
    )


def gaps(d):
    step = integer(d["step_seconds"], 1, 86400)
    start = integer(d["start"])
    count = integer(d["count"], 1, 5000)
    values = {}
    for r in rows(d["samples"], "second value", maximum=5000):
        index, rem = divmod(integer(r["second"]) - start, step)
        need(
            not rem and 0 <= index < count and index not in values,
            "时间重复、越界或不在采样点上",
        )
        number(r["value"])
        values[index] = r["value"]
    segments = 0
    table = []
    for i in range(count):
        if i in values and i - 1 not in values:
            segments += 1
        table.append(
            {
                "second": start + i * step,
                "value": values.get(i),
                "segment": segments if i in values else None,
            }
        )
    return export(
        "line-breaks",
        f"缺测 {count - len(values)} 点，曲线拆为 {segments} 段",
        {"segments": segments, "missing": count - len(values), "points": table},
        "second value segment",
        table,
    )


def features():
    return [
        Task(
            351,
            "同题对错迁移",
            "逐题比对两个版本，分离进步、退步和缺测。",
            {
                "pairs": (
                    "对错记录，缺测填 null",
                    [
                        {"id": "Q1", "before": False, "after": True},
                        {"id": "Q2", "before": True, "after": True},
                        {"id": "Q3", "before": None, "after": False},
                    ],
                )
            },
            transitions,
            "示例配对两题，净增比例 0.5。",
            "重复题号或非布尔判定拒绝。",
        ),
        Task(
            352,
            "训练测试题面重叠",
            "按 Unicode 兼容规范、大小写和空白筛查跨集复用。",
            {
                "items": (
                    "脱敏题面与分区",
                    [
                        {"id": "T1", "split": "train", "question": "Ａ  B"},
                        {"id": "E1", "split": "test", "question": "a b"},
                    ],
                )
            },
            split_check,
            "表内仅输出指纹和题号。",
            "缺任一分区时拒绝。",
        ),
        Task(
            353,
            "检索截位漏召回",
            "从有序文档编号计算宏平均召回率和平均首命中倒数。",
            {
                "k": ("前 K 项", 2),
                "queries": (
                    "标注和检索顺序",
                    [
                        {
                            "id": "Q1",
                            "gold": ["D1", "D2"],
                            "ranked": ["D3", "D1", "D2"],
                        },
                        {"id": "Q2", "gold": ["D4"], "ranked": []},
                    ],
                ),
            },
            retrieval,
            "榜外文档计漏召回，无命中贡献零。",
            "重复文档或无标注时拒绝。",
        ),
        Task(
            354,
            "分类混淆矩阵",
            "按真值和预测类别核对精确率、召回率和 F1。",
            {
                "labels": ("类别顺序", ["A", "B", "C"]),
                "cases": (
                    "逐项分类",
                    [
                        {"id": "Q1", "truth": "A", "prediction": "A"},
                        {"id": "Q2", "truth": "B", "prediction": "A"},
                    ],
                ),
            },
            confusion,
            "无分母的指标留空。",
            "未知类别拒绝。",
        ),
        Task(
            355,
            "置信度校准曲线",
            "复算分桶命中率、期望校准误差和 Brier 分数。",
            {
                "bins": ("等宽桶数", 2),
                "records": (
                    "置信度千分值与实际命中",
                    [
                        {"id": "Q1", "permille": 250, "hit": False},
                        {"id": "Q2", "permille": 1000, "hit": True},
                    ],
                ),
            },
            calibration,
            "1000 归入最后一桶。",
            "置信度越界拒绝。",
        ),
        Task(
            356,
            "样本结构效应拆解",
            "用基期样本占比重算本期总体命中率，分解变化百分点。",
            {
                "segments": (
                    "各组两期样本量与命中",
                    [
                        {"id": "A", "n0": 10, "hits0": 9, "n1": 20, "hits1": 18},
                        {"id": "B", "n0": 10, "hits0": 5, "n1": 5, "hits1": 3},
                    ],
                )
            },
            composition,
            "组内与结构贡献之和等于总体变动，允许显示舍入差。",
            "任一期空组或命中超量拒绝。",
        ),
        Task(
            357,
            "模型效率前沿",
            "同一评测批次内比较质量、时延和显存占用。",
            {
                "models": (
                    "同机同题配置",
                    [
                        {
                            "id": "M1",
                            "benchmark": "V1",
                            "quality": 88,
                            "latency_ms": 90,
                            "memory_mib": 2048,
                        },
                        {
                            "id": "M2",
                            "benchmark": "V1",
                            "quality": 88,
                            "latency_ms": 95,
                            "memory_mib": 2048,
                        },
                    ],
                )
            },
            frontier,
            "三项均不差且至少一项更优才构成支配。",
            "跨批次比较拒绝。",
        ),
        Task(
            358,
            "命中率误差线",
            "为二项命中率图准备 Wilson 区间上下界。",
            {
                "samples": (
                    "独立样本命中数和总数",
                    [{"id": "A", "hits": 0, "n": 10}, {"id": "B", "hits": 8, "n": 10}],
                )
            },
            intervals,
            "零命中仍保留正的上界。",
            "分母为零时拒绝。",
        ),
        Task(
            359,
            "柱图零点复核",
            "定位零点和数据端点的像素坐标，提示截断轴。",
            {
                "floor": ("纵轴下限", 70),
                "ceiling": ("纵轴上限", 100),
                "height": ("绘图区像素高度", 300),
                "values": (
                    "柱端值",
                    [{"id": "A", "value": 73}, {"id": "B", "value": 85}],
                ),
            },
            bars,
            "从顶向下计算，示例零点在第 1000 像素。",
            "图轴倒置或数据越界拒绝。",
        ),
        Task(
            360,
            "缺测折线断开",
            "按等间隔时间网格拆分可连续绘制的折线段。",
            {
                "start": ("起始秒", 10),
                "count": ("应采样点数", 4),
                "step_seconds": ("间隔秒数", 5),
                "samples": (
                    "已测点",
                    [
                        {"second": 10, "value": 2},
                        {"second": 20, "value": 0},
                        {"second": 25, "value": 5},
                    ],
                ),
            },
            gaps,
            "空值断开，真实零值保留。",
            "重复时间或网格外采样拒绝。",
        ),
    ]
