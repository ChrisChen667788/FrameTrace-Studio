from .v200 import form, field, number, nums, need, dump, label

SPEC = form(
    "盲孔与通孔复核",
    "以同一个孔号匹配两个视图。通孔的 depth 用 null，盲孔填入深度。",
    number("thickness", "板厚 mm", 12),
    number("minbase", "最低底厚 mm", 2),
    field("face", "正视孔型", "json", {"A": "通孔", "B": "盲孔"}),
    field("section", "剖面深度 mm", "json", {"A": None, "B": 8}),
)


def run(ctx, d):
    a, b = d["face"], d["section"]
    t = nums(d["thickness"])
    minimum = nums(d["minbase"])
    need(type(a) == type(b) == dict and 0 < len(a) <= 100 and len(b) <= 100)
    out = []
    issues = []
    for k in sorted(a.keys() | b.keys()):
        label(k)
        v = b.get(k)
        h = None
        if v is not None:
            h = round(t - nums(v), 6)
        msg = "一致"
        if k not in a or k not in b:
            msg = "缺少投影"
        elif a[k] not in ("盲孔", "通孔") or (v is None) != (a[k] == "通孔"):
            msg = "孔型冲突"
        elif h is not None and h < minimum:
            msg = "穿底" if h <= 0 else "余量不足"
        if msg != "一致":
            issues.append(k + " · " + msg)
        out.append(
            {
                "孔号": k,
                "标注": str(a.get(k, "—")),
                "深度 mm": v,
                "剩余 mm": h,
                "复核": msg,
            }
        )
    dump(ctx, "sections.json", out)
    return dict(
        summary=f"对照 {len(out)} 孔 · {len(issues)} 处异常",
        rows=out,
        warnings=issues,
        data=dict(issues=issues),
    )
