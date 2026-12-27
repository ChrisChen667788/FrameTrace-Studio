from ..enterprise8.team import credentials, guard, audit, task
from ..production import spec, result, text, num, option, need
from .v500 import now, stamp, code, positive

SPEC = spec(
    "版本租约与取回",
    "首次占用版本为零。主动释放、换证或切换修订后须按最新版本重新认领。",
    *credentials(),
    text("job", "工单", "SHOT-01"),
    option("mode", "操作", "查询", "认领", "续期", "释放"),
    num("version", "预期版本", 0, 0, 10**9, step=1),
    num("minutes", "租期 · 分钟", 10, 1, 120, step=1),
)


def run(ctx, d):
    job = code(d["job"])
    mode = d["mode"]
    need(mode in ("认领", "释放", "续期", "查询"), "未知动作")
    with guard(ctx, d) as (db, w):
        old = task(db, ctx, w, job)
        ver = old["version"] if old else 0
        active = bool(old and old["rev"] == ctx.v and old["until"] > now())
        if mode != "查询":
            need(w["role"] == "maker" and d["version"] == ver, "角色不匹配或工单已更新")
            if mode == "认领":
                need(
                    not active
                    and (
                        not old
                        or old["rev"] != ctx.v
                        or old["state"] in ("制作", "退回")
                    ),
                    "工单已被领取、送审或签发",
                )
            else:
                need(active and w["keyhash"] == old["holder_key"], "租约已失效")
            deadline = (
                0
                if mode == "释放"
                else min(w["until"], now() + 60 * positive(d["minutes"], 120))
            )
            db.execute(
                "insert or replace into ft8_job values(?,?,?,?,?,?,?,?,?,?,?)",
                (
                    ctx.pid,
                    w["tenant"],
                    job,
                    ctx.v,
                    w["name"],
                    w["keyhash"],
                    deadline,
                    ver + 1,
                    "制作",
                    "",
                    "",
                ),
            )
            audit(db, ctx, w, mode, dict(job=job, version=ver + 1))
            old = task(db, ctx, w, job)
            ver += 1
            active = deadline > now()
        rows = (
            [
                dict(
                    工单=job,
                    版本=ver,
                    修订=old["rev"],
                    状态=old["state"],
                    操作者=old["holder"],
                    有效至=stamp(old["until"]) if active else "—",
                )
            ]
            if old
            else []
        )
    return result(f"{job} · 工单版本 {ver}", rows, active=active, version=ver)
