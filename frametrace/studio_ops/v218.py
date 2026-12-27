from .v200 import form, field, need
from .v209 import resolve
from .v213 import combine

SPEC = form(
    "外部结构简化",
    "从本版装配树选取允许外观审样的实例。所有孔、产品名、层级、内部件及绝对机位均移除，输出匿名实体包络。",
    field("allow", "实例白名单", "json", ["LEFT", "RIGHT"]),
    field("confirm", "确认这些外形及相对距离均获准展示", "bool", False),
)


def run(ctx, d):
    need(d["confirm"] is True, "须确认哪些外观尺寸可展示")
    prior = ctx.latest("v209")
    need(prior, "请先在当前修订运行装配树与用料表")
    items = resolve(prior["data"]["parts"])
    names = d["allow"]
    need(
        type(names) == list
        and 1 <= len(names) <= 24
        and all(type(s) == str for s in names)
        and len(set(names)) == len(names),
        "需要不重复的允许列表",
    )
    chosen = []
    for k in names:
        src = next((it for it in items if it["id"] == k), None)
        need(src and src["share"], "列表含未允许或未知实例")
        node = {
            "part": "P" + str(len(chosen) + 1),
            "id": "E" + str(len(chosen) + 1),
            "xyz": src["pos"],
        }
        if src["kind"] == "box":
            node["box"] = src["size"]
        else:
            node["tube"] = [src["size"][0], 0, src["size"][2]]
        chosen.append(node)
    origin = chosen[0]["xyz"]
    for n in chosen:
        n["xyz"] = [a - b for a, b in zip(n["xyz"], origin)]
    exterior = resolve(chosen)
    report = combine(ctx, exterior, "envelope")
    text = (ctx.out / "envelope.step").read_text("ascii")
    need(
        "/Users/" not in text and "/Volumes/" not in text and chr(92) not in text,
        "外形文件含待核路径",
    )
    return dict(
        summary=f"独立重建 {len(exterior)} 个实体包络 · 内孔已封闭",
        rows=[
            {
                "编号": x["id"],
                "类型": "圆柱" if x["kind"] == "tube" else "箱体",
                "尺寸 mm": str(x["size"]),
            }
            for x in exterior
        ],
        data=dict(
            sha256=report["step_sha256"],
            assembly=prior["data"]["sha256"],
            solids=len(exterior),
        ),
        warnings=["仅作外观候选。原允许列表和内外分类仍须授权方逐件确认。"],
    )
