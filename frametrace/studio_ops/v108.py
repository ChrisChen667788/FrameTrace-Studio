from ..production import *

SPEC = spec(
    "工艺流向审查",
    "画箭头前核对端口方向、介质及隔离区。仅检查登记拓扑。",
    grid(
        "ports",
        "端口编号、方向、介质、区域",
        [
            dict(id="P1", dir="out", medium="水", zone="A"),
            dict(id="V1", dir="in", medium="水", zone="B"),
        ],
    ),
    grid("edges", "连接与穿越凭据", [dict(start="P1", end="V1", permit="")]),
)


def run(ctx, d):
    pts = seq(d["ports"])
    ps = {expect(x["id"]): x for x in pts}
    need(len(ps) == len(pts), "端口号重复")
    out = []
    issues = []
    for e in seq(d["edges"]):
        a, b = e["start"], e["end"]
        need(a in ps and b in ps, "端口缺失")
        p, q = ps[a], ps[b]
        why = []
        if p["dir"] != "out" or q["dir"] != "in":
            why.append("箭头方向")
        if expect(p["medium"]) != expect(q["medium"]):
            why.append("介质不符")
        if (
            expect(p["zone"]) != expect(q["zone"])
            and not str(e.get("permit", "") or "").strip()
        ):
            why.append("缺少穿区依据")
        out.append({"起点": a, "终点": b, "检查": "、".join(why) or "拓扑一致"})
        if why:
            issues.append(a + " → " + b + " · " + "、".join(why))
    dump(ctx, "edges.json", out)
    return result(f"{len(out)} 条连接，{len(issues)} 条待核", out, issues)
