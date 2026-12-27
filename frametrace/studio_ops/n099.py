"""Blind order allocation, then paired analysis with the plan's per-index targets."""

import secrets, statistics
from collections import defaultdict
from ..production import (
    spec,
    text,
    grid,
    option,
    need,
    seq,
    result,
    dump,
    real,
    fingerprint,
)
from .v500 import code, positive
from .n097 import digest

TARGETS = [
    -20,
    -25,
    -20,
    10,
    -15,
    10,
    -25,
    -30,
    10,
    -30,
    -30,
    -25,
    -30,
    -30,
    -25,
    -30,
    -30,
    15,
    -30,
    10,
]
ALL = {f"C{i + 1:02}": x for i, x in enumerate(TARGETS)} | {
    f"H{i:02}": 0 for i in range(1, 9)
}
SPEC = spec(
    "同题盲评与逐项判定",
    "仅向评委提供匿名文件，映射表单独保管。C04/06/09/20 使用百分数，其他 C 使用时间、成本或吞吐。H 使用质量分。",
    text("build", "构建包 SHA-256"),
    option("action", "阶段", "抽签", "判分"),
    grid(
        "cases",
        "每条为同一题目及两份作品的摘要，预算单位为分",
        [dict(id="A", metric="C01", prompt="", ours="", other="", cap=200)],
    ),
    grid("reviews", "每例一份独立评审，详情见 service8.md", []),
)


def run(ctx, d):
    build = digest(d["build"])
    plan = fingerprint([build, d["cases"]])
    cases = {}
    order = {}
    pairs = set()
    for c in seq(d["cases"], 800):
        k = code(c["id"])
        m = c["metric"]
        pair = (m, digest(c["prompt"]))
        need(
            m in ALL
            and k not in cases
            and digest(c["ours"]) != digest(c["other"])
            and pair not in pairs,
            "指标、题目或作品重复",
        )
        positive(c["cap"])
        cases[k] = c
        pairs.add(pair)
    if d["action"] == "抽签":
        need(not d["reviews"], "打分前先抽签")
        blind = []
        for k, c in cases.items():
            order[k] = "A" if secrets.randbits(1) else "B"
            blind.append(
                dict(
                    id=k,
                    metric=c["metric"],
                    prompt=c["prompt"],
                    **{
                        order[k]: c["ours"],
                        "A" if order[k] == "B" else "B": c["other"],
                    },
                )
            )
        dump(ctx, "reviewer.json", blind)
        dump(ctx, "private-map.json", order)
        return result(
            "已生成匿名顺序 · 只传 reviewer.json",
            warnings=["评委不可访问本机工作区。先清理作品内的身份信息。"],
            order=order,
            plan=plan,
            build=build,
            passed=False,
        )
    prior = ctx.latest("n099")
    need(
        prior and prior["data"]["plan"] == plan and prior["data"].get("order"),
        "先冻结同一份盲评清单",
    )
    order = prior["data"]["order"]
    groups = defaultdict(list)
    seen = set()
    for r in seq(d["reviews"], len(cases)):
        k = code(r["id"])
        need(k in cases and k not in seen, "未知样本或重复打分")
        seen.add(k)
        code(r["judge"])
        code(r["note"])
        c = cases[k]
        a, b = (r["A"], r["B"]) if order[k] == "A" else (r["B"], r["A"])
        for x in (a, b):
            real(x["value"], 0, 1e12)
            real(x["quality"], 0, 100)
            positive(x["cost"], lo=0)
            positive(x["retries"], lo=0)
            real(x["minutes"], 0)
            positive(x["errors"], lo=0)
            need(type(x["ok"]) == bool, "必须记录失败")
            if c["metric"] in ("C04", "C06", "C09", "C20"):
                real(x["value"], 0, 100)
        groups[c["metric"]].append((a, b, c["cap"]))
    rows = []
    for m, target in ALL.items():
        g = groups[m]
        scores = []
        ok = bool(g) and len(g) == sum(x["metric"] == m for x in cases.values())
        for a, b, cap in g:
            ok = (
                ok
                and a["ok"]
                and b["ok"]
                and max(a["cost"], b["cost"]) <= cap
                and not a["errors"]
                and a["quality"] >= b["quality"]
            )
            if target == 10 or target == 0:
                delta = a["value"] - b["value"]
            else:
                if not b["value"]:
                    ok = False
                delta = 100 * (a["value"] - b["value"]) / (b["value"] or 1)
            scores.append(delta)
        gain = round(statistics.median(scores), 4) if scores else None
        ok = ok and (gain <= target if target < 0 else gain >= target)
        rows.append(
            dict(
                指标=m,
                数量=len(g),
                目标=target,
                中位差=gain,
                失败次数=sum(int(not x["ok"]) for a, b, _ in g for x in (a, b)),
                我方费用分=sum(a["cost"] for a, b, _ in g),
                我方重试=sum(a["retries"] for a, b, _ in g),
                人工分钟=sum(a["minutes"] for a, b, _ in g),
                记录达线=ok,
            )
        )
    passed = all(x["记录达线"] for x in rows)
    dump(ctx, "comparison.json", dict(rows=rows, digest=fingerprint(d), build=build))
    return result(
        f"记录达线 {sum(x['记录达线'] for x in rows)}/28",
        rows,
        [
            "仅作初筛。未核评委独立性、各项次级指标、统计显著性与外部实测授权，不构成优胜声明。"
        ],
        source=fingerprint(d),
        pairs=[
            fingerprint([c["prompt"], c["ours"], c["other"]]) for c in cases.values()
        ],
        passed=passed,
        plan=plan,
        order=order,
        build=build,
    )
