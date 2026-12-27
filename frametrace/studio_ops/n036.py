from ..production import *

from .n034 import recipe
from .n017 import previous
import csv

SPEC = spec(
    "特征检验单与交付隔离",
    "输出坐标及独立量测差。可提交独立量具的全量孔表，必须另列逐项验收上限。",
    grid("observed", "独立读数，按特征编号索引 x y d z depth", {}),
    grid("limits", "批准误差限 mm，按特征编号逐项填写", {}),
    text("authority", "公差依据编号", ""),
)


def checked(ctx):
    r = recipe(ctx)
    a = previous(ctx, "n034")
    b = previous(ctx, "n035")
    need(
        a["recipe"] == r["id"] == b["recipe"]
        and a["report"]["step_sha256"] == b["step"]
        and b["passed"],
        "缺少合格的本版几何回读",
    )
    return r, a, b


def run(ctx, d):
    r, a, b = checked(ctx)
    obs = d["observed"]
    limits = d["limits"]
    items = {x["id"]: x for x in r["features"]}
    need(
        type(obs) == type(limits) == dict
        and (
            not obs
            and not limits
            or items.keys() == obs.keys() == limits.keys()
            and expect(d["authority"])
        ),
        "读数、公差与审批依据应覆盖所有特征",
    )
    authority = expect(d["authority"]) if obs else "未实测"
    need(
        not re.search(r"[\r\n\t]", authority) and authority[0] not in "=+-@",
        "公差依据编号含非法字符",
    )
    source = r["signature"] or r["source"]
    rows = []
    fail = []
    with (ctx.out / "inspection.csv").open("w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "feature",
                "axis",
                "nominal_mm",
                "step_mm",
                "measured_mm",
                "limit_mm",
                "status",
                "authority",
                "source",
                "recipe",
                "step",
                "step_epsilon_mm",
            ]
        )
        for u in b["measurements"]:
            i = u["id"]
            for k in ["x", "y", "d", "z", "depth"]:
                t = items[i][k]
                v = real(obs[i][k]) if obs else None
                l = real(limits[i][k], 0.000001, 10) if limits else None
                state = (
                    "未实测"
                    if v is None
                    else "超差"
                    if abs(v - t) > l + 1e-10
                    else "限内"
                )
                if state == "超差":
                    fail.append(i + "." + k)
                writer.writerow(
                    [
                        i,
                        k,
                        t,
                        u[k],
                        v,
                        l,
                        state,
                        authority,
                        source,
                        r["id"],
                        b["step"],
                        b["epsilon"],
                    ]
                )
                rows.append(
                    dict(
                        编号=i,
                        字段=k,
                        标称=t,
                        回读=u[k],
                        实测=v,
                        判定=state,
                        公差依据=authority,
                    )
                )
    out = dict(
        step=b["step"],
        recipe=r["id"],
        source=r["signature"],
        limits=limits,
        observed=obs,
        authority=d["authority"],
        fail=fail,
        quarantined=bool(fail),
        manufacturing_approved=False,
    )
    dump(ctx, "disposition.json", out)
    return result(
        "隔离 · 超差" if fail else "实测字段一致" if obs else "仅模型回读 · 无量具数据",
        rows,
        ["不构成制造或形位公差合格声明"],
        **out,
    )
