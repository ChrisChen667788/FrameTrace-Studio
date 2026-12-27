from ..production import *
from ..layers8 import index, migrate
from ..projects import Project

SPEC = spec(
    "迁移复核清单", "逐版回读来源，核对版本、单位和孔数。影子库迁移使用本机命令行。"
)


def run(c, d):
    rows = []
    with c.store.tx() as db:
        for v, body in db.execute(
            "select v,body from revision where pid=? order by v", (c.pid,)
        ):
            p = Project.model_validate_json(body)
            g = index(db, c.pid, v, p)
            params = p.params or {}
            rows.append(
                dict(
                    修订=v,
                    单位=params.get("unit", "—"),
                    孔数=params.get("hole_count", "—"),
                    原点=params.get("origin", "原数据未记录"),
                    对象=len(g["nodes"]),
                    指纹=fingerprint(g),
                )
            )
    dump(c, "migration-check.json", rows)
    return result(f"已核对 {len(rows)} 个修订", rows)
