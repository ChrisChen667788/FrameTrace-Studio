from ..production import *
from ..egress8 import schema, keys, inspect, permission

SPEC = spec(
    "派生成果授权图",
    "找出当前修订依赖的原件、制作结果和许可期限。",
    option("scope", "目标用途", "本机内审", "公开展示"),
)


def run(c, d):
    public = d["scope"] == "公开展示"
    rows = []
    with c.store.tx() as db:
        schema(db)
        for h in keys(c.project):
            rows.append(
                dict(
                    工序="项目",
                    摘要=h[:12],
                    状态=permission(db, h),
                    受限=bool(inspect(db, {h}, [], public)),
                )
            )
        for row in db.execute(
            "select op,parents,sources,until from derivation8 join studio_run using(rid) where pid=? and v=? order by seq desc limit 500",
            (c.pid, c.v),
        ):
            hashes = set(json.loads(row["sources"]))
            failures = inspect(
                db, hashes, [row["until"]] if row["until"] else [], public
            )
            rows.append(
                dict(
                    工序=row["op"],
                    父项=len(json.loads(row["parents"])),
                    摘要=len(hashes),
                    状态=str(failures[:3]) if failures else "无已知限制",
                    受限=bool(failures),
                )
            )
    dump(c, "sources.json", rows)
    return result(f"核对 {len(rows)} 项，受限 {sum(r['受限'] for r in rows)} 项", rows)
