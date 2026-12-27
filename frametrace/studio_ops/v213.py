from .v200 import form, need, dump
from .. import cad
from .v209 import resolve, assembly_field
from .v210 import check, solid
from .v204 import deliver

SPEC = form(
    "总成实体交接",
    "生成保留独立实体的 STEP、GLB 预览与实例映射。检测到体积穿入将拒绝出件。",
    assembly_field(),
)


def combine(ctx, items, name="assembly"):
    from OCP.BRep import BRep_Builder
    from OCP.TopoDS import TopoDS_Compound

    with cad._LOCK:
        if len(items) > 1:
            _, pairs = check(items)
            need(
                not pairs,
                "请先修正装配干涉 · " + "，".join("/".join(x) for x in pairs[:4]),
            )
        shape = TopoDS_Compound()
        builder = BRep_Builder()
        builder.MakeCompound(shape)
        for item in items:
            builder.Add(shape, solid(item))
        report = deliver(ctx, shape, sum(i["volume"] for i in items), name, len(items))
    return report


def run(ctx, d):
    items = resolve(d["parts"])
    need(len(items) > 1, "请选择装配体")
    report = combine(ctx, items)
    dump(
        ctx,
        "instances.json",
        dict(unit="mm", instances=items, step=report["step_sha256"]),
    )
    return dict(
        summary=f"已复验 {len(items)} 个实体 · {report['volume_mm3']:,.3f} mm³",
        data=report,
        rows=[
            {"实例": x["id"], "世界坐标 mm": str(x["pos"]), "件号": x["part"]}
            for x in items
        ],
        warnings=["STEP 按世界坐标交接，层级映射另存。未导出运动约束。"],
    )
