from ..production import spec, text, num, option, result, need
from .v500 import transaction, code, positive, now, stamp, role, can
from uuid import uuid4

SPEC = spec(
    "互斥工单租约",
    "先登记分工。认领后保存租约编号，续约与释放均需核对。更换成员分工使原租约失效。",
    option("action", "操作", "认领", "续约", "释放", "查看"),
    text("task", "工单号", "JOB-01"),
    option("kind", "工单类型", "制作", "复核", "交付"),
    text("owner", "成员代号", "制作A", from_op="v500", from_key="data.member"),
    num("minutes", "租期分钟", 20, 1, 240, step=1),
    text("token", "续约或释放用租约编号", ""),
)


def run(ctx, d):
    key = code(d["task"])
    action = d["action"]
    kind = d["kind"]
    need(
        kind in ("制作", "复核", "交付") and action in ("认领", "续约", "释放", "查看"),
        "任务类型或操作不受支持",
    )
    with transaction(ctx) as db:
        db.execute(
            """create table if not exists ops_lease(pid text not null, task text not null, kind text not null, owner text not null, seq integer not null, rev integer not null, token text not null, until integer not null,primary key(pid,task))"""
        )
        ts = now()
        prev = db.execute(
            "select * from ops_lease where pid=? and task=?", (ctx.pid, key)
        ).fetchone()
        valid = False
        if prev:
            current = role(db, ctx.pid, prev["owner"])
            valid = bool(
                prev["rev"] == ctx.v
                and prev["until"] > ts
                and can(current, prev["kind"], ts)
                and current["seq"] == prev["seq"]
            )
        if action == "查看":
            return result(
                "已被认领" if valid else "可重新认领",
                (
                    [
                        {
                            "持有人": prev["owner"],
                            "类型": prev["kind"],
                            "截至 UTC": stamp(prev["until"]),
                        }
                    ]
                    if valid
                    else []
                ),
                active=valid,
            )
        owner = code(d["owner"])
        grant = role(db, ctx.pid, owner)
        need(can(grant, kind, ts), "成员无此工单权限或授权已过期")
        if action == "认领":
            need(not valid, "工单已有有效租约，请等待释放或到期")
        else:
            need(
                valid
                and prev["owner"] == owner
                and kind == prev["kind"]
                and d["token"] == prev["token"],
                "租约失效、持有人或工单类型不匹配",
            )
            if action == "释放":
                db.execute(
                    "delete from ops_lease where pid=? and task=?", (ctx.pid, key)
                )
                return result("已释放工单", active=False)
        token = uuid4().hex
        until = min(grant["until"], ts + positive(d["minutes"], 240) * 60)
        if action == "续约":
            until = max(until, prev["until"])
        db.execute(
            "insert or replace into ops_lease values(?,?,?,?,?,?,?,?)",
            (ctx.pid, key, kind, owner, grant["seq"], ctx.v, token, until),
        )
        return result(
            action + "成功 · 请保留新编号",
            [
                {
                    "工单": key,
                    "持有人": owner,
                    "租约编号": token,
                    "截至 UTC": stamp(until),
                }
            ],
            active=True,
            token=token,
        )
