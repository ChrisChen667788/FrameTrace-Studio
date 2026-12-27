"""Freeze a per-build user/task matrix before individual outcomes are recorded."""

from ..production import (
    spec,
    text,
    grid,
    option,
    seq,
    result,
    dump,
    need,
    fingerprint,
    re,
)
from .v500 import code

GROUPS = ("新手", "进阶", "专家")
SPEC = spec(
    "三组试点预登记",
    "在每组登记五个匿名用户和适用任务。冻结后才能导入结果。缺席、受助和失败都进入分母。",
    text("build", "构建包 SHA-256"),
    option("action", "阶段", "预登记", "判分"),
    grid(
        "matrix",
        "每组五人及任务",
        [
            dict(group=g, users=[f"{i}-{n}" for n in range(1, 6)], tasks=["复建"])
            for i, g in enumerate(GROUPS)
        ],
    ),
    grid("events", "结果 · 使用匿名用户代号与独立回执编号", []),
)


def digest(x):
    need(isinstance(x, str) and re.fullmatch("[a-f0-9]{64}", x), "请填写小写 SHA-256")
    return x


def run(ctx, d):
    build = digest(d["build"])
    users = set()
    groups = set()
    tasks = {}
    plan = fingerprint([build, d["matrix"]])
    for r in seq(d["matrix"], 3):
        g = code(r["group"])
        u = [code(x) for x in seq(r["users"], 5)]
        t = [code(x) for x in seq(r["tasks"], 50)]
        need(
            g in GROUPS
            and g not in groups
            and len(set(u)) == 5
            and not users.intersection(u)
            and len(set(t)) == len(t),
            "需五个独立用户，任务不得重复",
        )
        users.update(u)
        groups.add(g)
        for a in t:
            tasks[g, a] = u
    need(len(groups) == 3, "需三组")
    prereg = d["action"] == "预登记"
    if prereg:
        need(not d["events"], "先冻结方案，再录入结果")
    else:
        last = ctx.latest("n097")
        need(
            last and last["data"]["registration"] == plan,
            "用户、任务或构建不同，请独立预登记",
        )
    outcomes = {}
    ids = set()
    for e in d["events"]:
        k = code(e["user"]), code(e["task"])
        ref = code(e["receipt"])
        need(
            k not in outcomes
            and ref not in ids
            and any(k[1] == a and k[0] in u for (g, a), u in tasks.items()),
            "重复用户回执或计划外任务",
        )
        need(
            all(type(e[x]) == bool for x in ("ok", "assisted", "critical")),
            "需登记完成、协助和严重错误",
        )
        outcomes[k] = e["ok"] and not e["assisted"] and not e["critical"]
        ids.add(ref)
    rows = []
    passed = not prereg and not any(e["critical"] for e in d["events"])
    for (g, a), u in tasks.items():
        n = sum(outcomes.get((x, a), False) for x in u)
        assigned = sum((x, a) in outcomes for x in u)
        rows.append(dict(组别=g, 任务=a, 记录=assigned, 独立完成=n, 计划=5))
        passed = passed and n >= 4 and assigned == 5
    dump(
        ctx,
        "pilot.json",
        dict(
            registration=plan, rows=rows, events=fingerprint(d["events"]), passed=passed
        ),
    )
    return result(
        "已预登记" if prereg else "试点记录达标" if passed else "试点缺证或未达标",
        rows,
        ["仅按导入记录计算。操作者独立性和真实身份需另行核对。"],
        registration=plan,
        source=fingerprint(d),
        passed=passed,
        build=build,
    )
