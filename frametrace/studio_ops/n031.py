from ..production import *

from .. import cad
from .n017 import previous, slug

SPEC = spec(
    "独立双录与差异定位",
    "复核人按原图逐项录入。示例数据仅供 FT101 演练。",
    text("operator", "录入人代号", "operator-A"),
    grid("params", "独立读数", cad.defaults()),
    grid(
        "tolerance",
        "逐项公差 mm",
        {
            k: 0 if k == "hole_count" else 0.1
            for k in cad.defaults()
            if k not in ("kind", "unit")
        },
    ),
    area("reason", "核对说明", "按原图核对孔系与厚度"),
    grid("reasons", "逐字段理由，可选，未单列时沿用核对说明", {}),
)


def run(ctx, d):
    a = previous(ctx, "n030")
    need(previous(ctx, "n029")["id"] == a["sheet"], "原图已更新，请重新抽取")
    diff = []
    for section in ("params", "tolerance"):
        b = d[section]
        x = a[section]
        need(type(b) == dict, "必须填写尺寸表")
        for k in sorted(set(x) | set(b)):
            if k not in b or k not in x or b[k] != x[k] or type(b[k]) == bool:
                diff.append(
                    dict(
                        表=section,
                        字段=k,
                        候选=x.get(k),
                        复录=b.get(k),
                        定位=",".join(
                            f"{z['page']}.{z['line']}" for z in a["anchors"].get(k, [])
                        ),
                    )
                )
    reasons = d.get("reasons", {})
    need("fields" in a, "请重新提取以保存逐字段来源")
    need(
        type(reasons) == dict and reasons.keys() <= a["fields"].keys(),
        "复核理由包含未知字段",
    )
    fields = {}
    for name, record in a["fields"].items():
        review = dict(
            field=name,
            origin=record["id"],
            extractor=record["extractor"],
            operator=slug(d["operator"]),
            reason=expect(reasons.get(name, d["reason"])),
            reason_scope="field" if name in reasons else "sheet",
            second=d["params"].get(name),
            second_tolerance=d["tolerance"].get(name),
            difference=any(r["字段"] == name for r in diff),
        )
        review["id"] = fingerprint(review)
        fields[name] = review
    out = dict(
        fields=fields,
        candidate=a["id"],
        differences=diff,
        operator=slug(d["operator"]),
        reason=expect(d["reason"]),
        state="hold" if diff or a["issues"] else "review",
    )
    out["id"] = fingerprint(out)
    dump(ctx, "review.json", out)
    return result(
        "待签认" if out["state"] == "review" else "退回核对", diff, a["issues"], **out
    )
