"""Compare local rule decisions, optional BGE and non-executing fusion on synthetic tasks."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from hashlib import sha256
from pathlib import Path
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.advisor.catalog import registry
from frametrace.advisor.router import decide
from frametrace.advisor.semantic import suggest


def shadow(rule, semantic):
    """Rank evidence without invoking a tool. A top-score tie is an abstention."""
    if rule["status"] == "blocked":
        return [], None
    hidden = set(rule["excluded"])
    # Use rank evidence rather than treating a cosine as a probability.
    scores = {}
    for i, row in enumerate(semantic[:4]):
        if row["id"] not in hidden:
            scores[row["id"]] = 8 - 2 * i
    for i, row in enumerate(rule["options"][:4]):
        key = row["id"]
        if key in hidden:
            continue
        scores[key] = scores.get(key, 0) + (4 - i if row["matched"] else 1)
    if rule["status"] == "matched" and len(rule["steps"]) == 1:
        step = rule["steps"][0]
        if step["id"] not in hidden and step.get("score", 0) >= 26:
            scores[step["id"]] = scores.get(step["id"], 0) + 3
    top = sorted(scores, key=lambda k: (-scores[k], k))[:4]
    first = (
        top[0] if top and (len(top) == 1 or scores[top[0]] != scores[top[1]]) else None
    )
    return top, first


def p95(times):
    return sorted(times)[math.ceil(0.95 * len(times)) - 1] if times else None


def evaluate(raw):
    if os.getenv("FT_ADVISOR_EMBED") != "1":
        raise ValueError("请显式开启本机 BGE")
    tasks = json.loads(raw)
    keys = set(registry())
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("请提供非空合成试题列表")
    summary = {key: {"first": 0, "top4": 0} for key in ("rule", "bge", "shadow")}
    controls = {"count": 0, "correct": 0, "false_match": 0}
    elapsed = []
    semantic_ms = []
    rows = []
    count = 0
    decide("检查工程资料")
    for index, item in enumerate(tasks):
        task = item["prompt"]
        t = perf_counter_ns()
        rule = decide(task)
        elapsed.append(round((perf_counter_ns() - t) / 1e6, 4))
        steps = [s["id"] for s in rule["steps"]]
        detail = {
            "index": index,
            "status": rule["status"],
            "steps": steps,
            "rule_ms": elapsed[-1],
        }
        expected = item["expected"]
        if expected in ("ask", "blocked"):
            controls["count"] += 1
            controls["correct"] += int(rule["status"] == expected)
            controls["false_match"] += int(rule["status"] == "matched")
        elif expected in keys:
            count += 1
            candidates = []
            if rule["status"] != "blocked":
                t = perf_counter_ns()
                candidates = suggest(task)
                semantic_ms.append(round((perf_counter_ns() - t) / 1e6, 4))
                if not candidates:
                    raise RuntimeError("语义服务不可用，停止本轮计分")
                detail["bge_ms"] = semantic_ms[-1]
            ranked, winner = shadow(rule, candidates)
            top = [v["id"] for v in candidates]
            choices = {
                "rule": (
                    [r["id"] for r in rule["options"][:4]],
                    steps[0]
                    if rule["status"] == "matched" and len(steps) == 1
                    else None,
                ),
                "bge": (top, top[0] if top else None),
                "shadow": (ranked, winner),
            }
            for name, (options, first) in choices.items():
                summary[name]["first"] += int(expected == first)
                summary[name]["top4"] += int(expected in options)
                detail[name] = {"first": first, "options": options}
        else:
            raise ValueError("期望标签未登记")
        rows.append({**detail, "expected": expected})
    return {
        "schema": "ft-shadow/1",
        "source_sha256": sha256(raw).hexdigest(),
        "advisory_only": True,
        "tasks": count,
        "controls": controls,
        "counts": summary,
        "rule_warm_p95_ms": p95(elapsed),
        "bge_first_ms": semantic_ms[0] if semantic_ms else None,
        "bge_warm_p95_ms": p95(semantic_ms[1:]),
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error("请使用新报告路径")
    report = evaluate(args.source.read_bytes())
    with args.out.open("x", encoding="utf-8") as dest:
        json.dump(report, dest, ensure_ascii=False, indent=2)
    print(
        json.dumps({k: v for k, v in report.items() if k != "rows"}, ensure_ascii=False)
    )
