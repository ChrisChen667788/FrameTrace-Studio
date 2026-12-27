from ..production import spec, text, num, need, upload, result, dump, real
from .v500 import code
from . import v208

SPEC = spec(
    "Tripo 毛坯与修整件对照",
    "上传毛坯和应用变换后的 Blender 单网格 GLB，按最长局部外包尺寸验收。只进配景候选库。",
    upload("rough", "原毛坯", ".glb"),
    upload("final", "修整后", ".glb"),
    num("span", "核定最长边 mm", 100, 0.001, 1e7),
    num("tolerance", "允许偏差 mm", 0.1, 0, 1000),
    text("source", "渠道及版本代号"),
    text("ticket", "修整及许可复核编号"),
)


def run(ctx, d):
    source = code(d["source"])
    ticket = code(d["ticket"])
    need(
        d.get("rough") and d.get("final") and d["rough"] != d["final"],
        "须提供不同的毛坯与修整件",
    )
    base = v208.run(ctx, dict(model=d["rough"], source="Tripo 毛坯", basis=""))["data"]
    info = v208.run(
        ctx, dict(model=d["final"], source="已核尺度", unit=1000, basis=ticket)
    )["data"]
    need(
        not info["external_refs"]
        and not base["external_refs"]
        and not info["transformed"]
        and len(info["rows"]) == 1,
        "请内嵌外链、应用变换并合并网格",
    )
    size = max(map(float, info["rows"][0]["局部包围尺寸 mm"].split(" × ")))
    diff = abs(real(d["span"], 0.001, 1e7) - size)
    need(
        size > 0 and diff <= real(d["tolerance"], 0, 1000) + 1e-7,
        "修整件与核定比例不符",
    )
    data = dict(
        source=source,
        ticket=ticket,
        original=base["sha256"],
        final=info["sha256"],
        engineering=False,
        delta_mm=round(diff, 6),
        vertices=[base["vertex_count"], info["vertex_count"]],
    )
    dump(ctx, "scenery.json", data)
    (ctx.out / "candidate.glb").write_bytes(d["final"])
    return result(
        "配景候选 · 最长边 " + str(size) + " mm",
        info["rows"],
        ["只核对局部顶点外包尺寸。工程件、拓扑和制造公差仍需复核。"],
        **data,
    )
