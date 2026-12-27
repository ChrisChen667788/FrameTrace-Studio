from ..production import *
from ..projects import Project

SPEC = spec(
    "原文逆向索引",
    "遍历本机已保存版本，按原文、来源名或原文完整摘要查找影响范围。",
    text("q", "原句或出处", "B03"),
    toggle("history", "包含旧修订", True),
)


def run(ctx, d):
    key = expect(d["q"], 300).casefold()
    rows = []
    with ctx.store.tx() as db:
        for row in db.execute(
            "select pid,v,body from revision r where ? or v=(select max(v) from revision where pid=r.pid) order by pid,v",
            (d["history"],),
        ):
            p = Project.model_validate_json(row["body"])
            for s in p.shots:
                h = hashlib.sha256(s.quote.encode()).hexdigest()
                if key == h or key in (s.source + " " + s.quote).casefold():
                    rows.append(
                        {
                            "项目": p.title,
                            "项目键": row["pid"],
                            "修订": row["v"],
                            "镜头": s.id,
                            "来源": s.source,
                            "原句": s.quote,
                            "摘要": h,
                        }
                    )
    dump(ctx, "affected.json", rows)
    return result(
        f"命中 {len(rows)} 个镜头 · {len(set(x['项目键'] for x in rows))} 个项目",
        rows[:200],
    )
