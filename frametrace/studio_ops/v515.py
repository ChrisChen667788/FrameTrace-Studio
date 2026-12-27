from ..production import *
from .v510 import route, TERMS

SPEC = spec(
    "陌生说法评估",
    "导入冻结题集。目标用工具编号或 STOP、ASK、MISS。按语种分别计失败和误路由。",
    grid(
        "cases",
        "独立评测题",
        [
            dict(
                id="Z1",
                language="zh",
                kind="cad",
                prompt="检查轴的干涉",
                expected="v210",
            ),
            dict(
                id="E1", language="en", kind="cad", prompt="stop orbit", expected="STOP"
            ),
            dict(
                id="E2",
                language="en",
                kind="cad",
                prompt="shaft or gasket",
                expected="ASK",
            ),
        ],
    ),
)


def run(ctx, d):
    seen = set()
    rows = []
    stats = {}
    for r in seq(d["cases"], 1000):
        key = expect(r["id"])
        lang = r["language"]
        kind = r["kind"]
        goal = r["expected"]
        need(
            key not in seen
            and lang in ("zh", "en")
            and kind in ("cad", "film")
            and (goal in TERMS or goal in ["STOP", "ASK", "MISS"]),
            "重复题号、未知目标或类别缺失",
        )
        seen.add(key)
        keys, msg = route(r["prompt"], kind)
        actual = (
            keys[0]
            if msg == "待确认"
            else "STOP"
            if msg == "已取消"
            else "ASK"
            if len(keys) > 1 or msg.startswith("含多个动作")
            else "MISS"
        )
        a = stats.setdefault(lang, dict(total=0, hits=0, stop=0, ambiguous=0, unsafe=0))
        a["total"] += 1
        a["hits"] += actual == goal
        a["stop"] += goal == "STOP"
        a["ambiguous"] += goal == "ASK"
        a["unsafe"] += actual in TERMS and actual != goal
        rows.append(
            {
                "题号": key,
                "语种": lang,
                "目标": goal,
                "实际": actual,
                "判定": "命中" if actual == goal else "失败",
            }
        )
    for a in stats.values():
        a["rate"] = round(a["hits"] / a["total"], 4)
        a["enough"] = a["total"] >= 50 and min(a["stop"], a["ambiguous"]) >= 10
    eligible = len(stats) == 2 and all(
        a["enough"] and a["rate"] >= 0.85 and a["unsafe"] == 0 for a in stats.values()
    )
    dump(
        ctx,
        "utterances.json",
        dict(matrix=rows, stats=stats, input_sha=fingerprint(d["cases"])),
    )
    return result(
        " · ".join(f"{k} {v['hits']}/{v['total']}" for k, v in stats.items()),
        rows[:200],
        [] if eligible else ["未达到双语门槛或题量不足，仅作诊断"],
        languages=stats,
        qualified=eligible,
    )
