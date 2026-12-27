"""Summarize manual field_trials.html exports without promoting them to acceptance.

python tools/field_summary.py participant-*.json --out summary.json
"""

import argparse
import json
import math
import re
import statistics
from collections import defaultdict
from pathlib import Path

IDS = tuple("A" + str(i) for i in range(1, 6)) + tuple(
    "B" + str(i) for i in range(1, 7)
)
GROUPS = ("novice", "professional", "rehearsal")


def require(test, why):
    if not test:
        raise ValueError(why)


def checked(doc):
    require(
        isinstance(doc, dict) and doc.get("schema") == "frametrace.field.v1",
        "文件格式错误",
    )
    require(
        doc.get("collection") == "manual"
        and doc.get("independentVerification") is False
        and doc.get("deviceEvidence") == "self_reported",
        "只接收手工观察记录",
    )
    meta = doc.get("meta")
    require(isinstance(meta, dict), "缺少场次信息")
    group = meta.get("cohort")
    require(
        group in GROUPS and doc.get("rehearsal") is (group == "rehearsal"),
        "演练与正式分组标志冲突",
    )
    code = meta.get("code")
    require(
        isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_-]{3,18}", code),
        "匿名编号不合法",
    )
    tasks = doc.get("tasks")
    require(
        isinstance(tasks, list)
        and all(
            isinstance(x, list) and len(x) == 3 and all(isinstance(t, str) for t in x)
            for x in tasks
        )
        and tuple(x[0] for x in tasks) == IDS,
        "题单不一致",
    )
    records = doc.get("records")
    require(isinstance(records, list), "缺少已确认记录")
    trials = defaultdict(list)
    for row in records:
        require(isinstance(row, dict) and row.get("id") in IDS, "任务编号不合法")
        result = row.get("result")
        require(result in ("完成", "未完成", "放弃", "未执行"), "任务结果不合法")
        for field in ("steps", "errors", "helps"):
            require(
                type(row.get(field)) is int
                and 0 <= row[field] <= (9999 if field == "steps" else 999),
                "步骤、失败或求助次数不合法",
            )
        require(result != "完成" or row["steps"] > 0, "完成项缺少操作步骤")
        elapsed = row.get("elapsedMs")
        if result == "未执行":
            require(elapsed is None, "未执行项不能计时")
        else:
            require(type(elapsed) is int and elapsed > 0, "实际执行项缺少有效耗时")
            start, end = row.get("started"), row.get("ended")
            require(
                type(start) is int and type(end) is int and end - start == elapsed,
                "计时起止不一致",
            )
        evidence = row.get("evidence")
        require(evidence is None or isinstance(evidence, str), "证据代号格式错误")
        trials[row["id"]].append(row)
    return group, code.casefold(), trials


def timing(rows):
    xs = sorted(r["elapsedMs"] for r in rows)
    return {
        "n": len(xs),
        "p50": statistics.median(xs) if xs else None,
        "p95": xs[math.ceil(0.95 * len(xs)) - 1] if xs else None,
    }


def metrics(rows):
    n = len(rows)

    def rate(x):
        return round(x / n, 6) if n else None

    won = [r for r in rows if r["result"] == "完成"]
    helped = sum(r["helps"] > 0 for r in rows)
    missing = [
        r for r in rows if (r.get("evidence") or "").strip().upper() in ("", "NONE")
    ]
    return {
        "attempted": n,
        "completed": len(won),
        "incomplete": sum(r["result"] == "未完成" for r in rows),
        "abandoned": sum(r["result"] == "放弃" for r in rows),
        "completionRate": rate(len(won)),
        "unassistedCompletionRate": rate(sum(not r["helps"] for r in won)),
        "requestedHelp": helped,
        "helpRate": rate(helped),
        "helpEvents": sum(r["helps"] for r in rows),
        "failureEvents": sum(r["errors"] for r in rows),
        "steps": sum(r["steps"] for r in rows),
        "missingEvidence": len(missing),
        "completedWithoutEvidence": sum(r["result"] == "完成" for r in missing),
        "elapsedMs": timing(rows),
        "completionMs": timing(won),
    }


def aggregate(sessions, ids):
    missing = skip = repeat = retaken = 0
    first = []
    rest = []
    for session in sessions:
        for key in ids:
            rows = session.get(key, [])
            attempted = [r for r in rows if r["result"] != "未执行"]
            repeat += max(0, len(rows) - 1)
            if not rows:
                missing += 1
            elif not attempted:
                skip += 1
            else:
                first.append(attempted[0])
                rest.extend(attempted[1:])
                retaken += len(attempted) > 1
    return {
        "assigned": len(ids) * len(sessions),
        "unfilled": missing,
        "notRun": skip,
        "first": metrics(first),
        "extraRecords": repeat,
        "retakenTasks": retaken,
        "retests": metrics(rest),
    }


def summarize(docs):
    groups = {k: [] for k in GROUPS}
    seen = set()
    formal_tasks = None
    for doc in docs:
        cohort, code, trials = checked(doc)
        require(code not in seen, "重复匿名编号，请仅保留同一场次的最终导出")
        seen.add(code)
        if cohort != "rehearsal":
            if formal_tasks is None:
                formal_tasks = doc["tasks"]
            require(formal_tasks == doc["tasks"], "正式场次题目内容不一致")
        groups[cohort].append(trials)

    def report(group):
        sessions = groups[group]
        return {
            "participants": len(sessions),
            "common": aggregate(sessions, IDS[:5]),
            "advanced": aggregate(sessions, IDS[5:]),
            "tasks": {k: aggregate(sessions, [k]) for k in IDS},
        }

    return {
        "schema": "frametrace.field.summary.v1",
        "collection": "manual",
        "deviceEvidence": "self_reported",
        "independentVerification": False,
        "formalParticipants": len(groups["novice"]) + len(groups["professional"]),
        "formal": {k: report(k) for k in GROUPS[:2]},
        "rehearsal": report("rehearsal"),
        "definitions": [
            "以每人每题首个实际执行记录为首试，放弃计入执行分母。只有未执行记录记为未执行，无确认记录记为未填。忽略草稿。",
            "完成率、无求助完成率、求助率的分母均为对应实际执行次数。空分母输出 null。失败与求助事件数及步骤为合计。",
            "耗时单位为毫秒，分别报告全部执行与完成项。P50 为中位数，P95 取向上取整顺序统计量。",
            "额外记录含跳过，重测仅含后续实际执行。缺失或 NONE 为缺证据。有代号不表示证据已核验。演练与正式场次独立。",
        ],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("inputs", nargs="+", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    try:
        require(
            all(path.resolve() != args.out.resolve() for path in args.inputs),
            "不能覆盖观察原件",
        )
        report = summarize(
            json.loads(path.read_text(encoding="utf-8")) for path in args.inputs
        )
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(
            json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
    except (ValueError, OSError) as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
