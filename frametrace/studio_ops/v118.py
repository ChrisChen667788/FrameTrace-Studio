from ..production import *
from .v116 import table

SPEC = spec(
    "撤回与旧包拦截",
    "撤回立即阻止本机再下载该交接包。已转出的副本仍需另行通知接收人。",
    text("token", "交接单号", "", from_op="v116", from_key="data.token"),
    text("reason", "撤回依据"),
    toggle("confirm", "确认撤回此单"),
)


def run(ctx, d):
    need(d["confirm"], "须显式确认撤回")
    with ctx.store.tx() as db:
        table(db)
        n = db.execute(
            "update studio_clearance set revoked=? where pid=? and token=? and revoked is null",
            (expect(d["reason"]), ctx.pid, expect(d["token"])),
        ).rowcount
        need(n == 1, "交接单不存在或已经撤回")
    return result("已停用交接单 · " + d["token"][:10], token=d["token"])
