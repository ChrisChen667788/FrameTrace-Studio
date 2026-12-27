from ..production import *

SPEC = spec(
    "证据争议清单",
    "同一事实按日期和证据等级分别核实。",
    text("asof", "核验日", "2026-01-05"),
    grid(
        "claims",
        "待核论断",
        [
            dict(
                key="转速",
                value="600 rpm",
                source="现场",
                since="2026-01-01",
                until="2026-12-31",
                ref="表一",
            ),
            dict(
                key="转速",
                value="650 rpm",
                source="同类参考",
                since="2026-01-01",
                until="2026-12-31",
                ref="样本一",
            ),
        ],
    ),
)


def run(ctx, d):
    t = date.fromisoformat(d["asof"])
    groups = {}
    rows = []
    issues = []
    for c in seq(d["claims"]):
        k = expect(c["key"])
        value = expect(c["value"])
        src = expect(c["source"])
        ref = expect(c["ref"])
        lo, hi = date.fromisoformat(c["since"]), date.fromisoformat(c["until"])
        need(lo <= hi, "日期顺序错误")
        state = "在期现场依据" if src == "现场" else "非现场，仅供参考"
        if not lo <= t <= hi:
            state = "不在有效期"
        else:
            groups.setdefault(k, set()).add(value)
        rows.append({"论断": k, "值": value, "出处": ref, "等级": src, "范围": state})
        if state != "在期现场依据":
            issues.append(ref + " · " + state)
    for k, vals in groups.items():
        if len(vals) > 1:
            issues.append(k + " 数值冲突，须裁决")
    dump(ctx, "conflicts.json", dict(rows=rows, issues=issues))
    return result(
        f"{len(rows)} 个证据条目 · {len(issues)} 项待查", rows, issues, clear=not issues
    )
