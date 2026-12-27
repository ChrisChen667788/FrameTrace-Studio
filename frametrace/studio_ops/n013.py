from ..production import *
from ..layers8 import index

SPEC = spec(
    "本机制作简报",
    "核对材料，按原修订保留知识、资产、镜头和声音的独立索引。",
    text("purpose", "用途", "技术内审"),
    text("audience", "观众", "项目组"),
)


def run(c, d):
    with c.store.tx() as db:
        g = index(db, c.pid, c.v, c.project)
    rows = [dict(对象=x["id"], 摘要=x["signature"][:12]) for x in g["nodes"].values()]
    missing = (
        ["图纸及尺寸来源"]
        if c.project.kind == "cad" and not c.project.reference
        else []
    )
    missing += [s.id + " 缺来源" for s in c.project.shots if not s.quote]
    doc = dict(
        revision=c.v,
        purpose=expect(d["purpose"]),
        audience=expect(d["audience"]),
        graph=g,
        missing=missing,
    )
    dump(c, "brief.json", doc)
    (c.out / "brief.md").write_text(
        f"# {c.project.title}\n\n{doc['purpose']} · {doc['audience']} · R{c.v}\n\n"
        + "\n".join("- " + r["对象"] + " " + r["摘要"] for r in rows)
        + "\n\n待补："
        + ("、".join(missing) or "未发现基础缺项")
    )
    return result(
        f"{len(rows)} 个对象，{len(g['edges'])} 条引用",
        rows,
        missing,
        signature=fingerprint(g),
    )
