from ..production import *
from ..changes8 import install

SPEC = spec(
    "确认与取消记录",
    "汇总本地保存提案的终态和过期状态，只展示摘要与修订号。",
    toggle("all", "包括过往修订", True),
)


def run(c, d):
    with c.store.tx() as db:
        install(db)
        rows = [
            dict(x)
            for x in db.execute(
                """select v as 修订,case when status='open' and until<=unixepoch() then 'expired' else status end as 状态, substr(signature,1,12) as 摘要,stamp as UTC from proposal8 where pid=? and (? or v=?) order by rowid desc limit 500""",
                (c.pid, d["all"], c.v),
            )
        ]
    dump(c, "decisions.json", rows)
    return result(
        f"最近 {len(rows)} 次提案 · 已确认 {sum(x['状态'] == 'accept' for x in rows)} 次",
        rows,
    )
