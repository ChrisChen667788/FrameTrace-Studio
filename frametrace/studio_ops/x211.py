"""Global bounds on driven coordinates from a difference-constraint graph."""

from ..production import spec, grid, need, seq, real, dump, result, fingerprint
from . import n037
from math import inf, isfinite
from copy import deepcopy

SPEC = spec(
    "关节行程与欠约束求解",
    "基于相对机械限位推导所有可动关节的绝对上下限。采用同向轴的带符号驱动量，零基准为 BASE。支持滑移和非环绕转角。",
    grid(
        "parts",
        "实例与驱动值，忽略已有 limits",
        [{k: v for k, v in p.items() if k != "limits"} for p in n037.BOM],
    ),
    grid(
        "stops",
        "约束下界 ≤ 关节值 − 基准值 ≤ 上界",
        [
            dict(joint="B02", reference="BASE", low=-55, high=55),
            dict(joint="C03", reference="BASE", low=-4, high=16),
        ],
    ),
    kind="cad",
)


def run(ctx, d):
    parts = deepcopy(seq(d["parts"], 48))
    index = {x["id"]: x for x in parts}
    need(len(index) == len(parts) and "BASE" not in index, "重复标识或占用基准名")
    joints = {k: p for k, p in index.items() if p["joint"] != "fixed"}
    need(joints, "没有可动关节")
    ids = ["BASE", *joints]
    m = {k: {t: 0 if t == k else inf for t in ids} for k in ids}
    drive = {"BASE": 0, **{k: real(p["drive"]) for k, p in joints.items()}}
    constraints = []
    for item in seq(d["stops"], 512):
        i, j = item["reference"], item["joint"]
        need(i in ids and j in joints and i != j, "未识别的关节对")
        if i != "BASE":
            need(
                all(index[i][f] == index[j][f] for f in ("joint", "axis", "parent")),
                "耦合只适用同一父件、同向且同类关节",
            )
        lo, hi = real(item["low"]), real(item["high"])
        need(lo <= hi, "限位顺序错误")
        m[i][j] = min(m[i][j], hi)
        m[j][i] = min(m[j][i], -lo)
        constraints.append((i, j, lo, hi))
    for k in ids:
        for i in ids:
            for j in ids:
                m[i][j] = min(m[i][j], m[i][k] + m[k][j])
    need(all(m[k][k] >= -1e-10 for k in ids), "约束冲突，限位无解")
    missing = [
        k for k in joints if not (isfinite(m["BASE"][k]) and isfinite(m[k]["BASE"]))
    ]
    need(not missing, "欠约束，请补充基准限位 · " + ",".join(missing))
    for i, j, lo, hi in constraints:
        need(
            lo <= 0 <= hi and lo <= drive[j] - drive[i] <= hi,
            f"{j} 对 {i} 初位或目标驱动越界",
        )
    rows = []
    for k, p in index.items():
        p["limits"] = [-m[k]["BASE"], m["BASE"][k]] if k in joints else [0, 0]
        rows.append(
            dict(
                实例=k,
                下限=p["limits"][0],
                上限=p["limits"][1],
                驱动=p["drive"],
                单位="°" if p["joint"] == "hinge" else "mm",
            )
        )
    n037.run(ctx, dict(parts=parts, replace={}, focus=next(iter(joints))))
    dump(
        ctx,
        "travel.json",
        dict(parts=parts, constraints=d["stops"], digest=fingerprint(d)),
    )
    return result(
        f"{len(joints)} 轴绝对行程已求出",
        rows,
        ["按给定限位和同步线性驱动求解，未从实体几何推断挡块。"],
        parts=parts,
    )
