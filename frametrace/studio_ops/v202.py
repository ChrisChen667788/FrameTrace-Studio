from .v200 import form, field, need, dump
from .. import cad

EX = {k: v for k, v in cad.defaults().items() if k not in ("kind", "unit")}
SPEC = form(
    "双录尺寸裁决",
    "左栏可接矢量摘取值。右栏请独立抄录。选择当前同族零件核对，两栏单位均为毫米。",
    field("left", "标称值 A", "json", EX, from_op="v201", from_key="data.fields"),
    field("right", "复核值 B", "json", EX),
    field("unit", "已确认两份单位都为 mm", "bool", False),
)


def run(ctx, d):
    a, b = d["left"], d["right"]
    need(isinstance(a, dict) and isinstance(b, dict))
    keys = set(ctx.project.params) - {"kind", "unit"}
    need(not (set(a) | set(b)) - keys, "字段与当前参数族不匹配")
    issues = []
    rows = []
    if d["unit"] is not True:
        issues.append("单位未核实")
    prior = ctx.latest("v201")
    if prior and a == prior["data"]["fields"] and prior["data"]["issues"]:
        issues += prior["data"]["issues"]
    for k in sorted(keys):
        ok = (
            k in a
            and k in b
            and a[k] == b[k]
            and type(a[k]) in (int, float)
            and type(b[k]) in (int, float)
        )
        if not ok:
            issues.append(cad.NAMES[k] + " 待核")
        rows.append(
            {
                "标注": cad.NAMES[k],
                "A": str(a.get(k, "—")),
                "B": str(b.get(k, "—")),
                "一致": "是" if ok else "否",
            }
        )
    if not issues:
        p = cad.validate(dict(kind=ctx.project.params["kind"], unit="mm", **a))
        cad.validate(dict(kind=p["kind"], unit="mm", **b))
        dump(ctx, "dimensions.json", p)
    return dict(
        summary="可用新建项目导入尺寸 JSON" if not issues else "尺寸单暂挂",
        warnings=issues,
        rows=rows,
        data=dict(match=not issues),
    )
