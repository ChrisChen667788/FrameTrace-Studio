from ..enterprise8.team import credentials, guard
from ..production import spec, result, need, dump, fingerprint, json

SPEC = spec(
    "团队审计链回读",
    "负责人核验团队交易序列及项目隔离范围。离线清单不含凭据或原始文件。",
    *credentials(),
)


def run(ctx, d):
    rows = []
    prev = ""
    with guard(ctx, d, "owner") as (db, w):
        for r in db.execute(
            "select * from ft8_log where pid=? and tenant=? order by seq",
            (ctx.pid, w["tenant"]),
        ):
            vals = tuple(
                r[k]
                for k in (
                    "pid",
                    "tenant",
                    "rev",
                    "actor",
                    "action",
                    "payload",
                    "prev",
                    "at",
                )
            )
            need(
                r["prev"] == prev and r["digest"] == fingerprint(vals), "审计链校验失败"
            )
            prev = r["digest"]
            rows.append(
                dict(
                    序号=r["seq"],
                    修订=r["rev"],
                    操作者=r["actor"],
                    动作=r["action"],
                    工单=json.loads(r["payload"]).get("job", "—"),
                    摘要=prev,
                )
            )
    dump(ctx, "audit.json", dict(entries=rows, head=prev))
    return result(
        f"已回读 {len(rows)} 条记录",
        rows[-100:],
        ["摘要链可检测意外修改，不能替代外部可信签章。"],
        count=len(rows),
        head=prev,
    )
