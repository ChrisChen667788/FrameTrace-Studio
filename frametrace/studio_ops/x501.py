"""Manual statement ingestion, two names, immutable receipts."""

from ..production import spec, text, num, option, result, dump, need
from ..enterprise8.meter import reconcile, summary, outcome
from .v500 import code, positive, transaction

SPEC = spec(
    "供应商账单与失败成本",
    "先预占。登记后冻结，第二位复核人录入相同单据核销。实读回片在「回片实读与合格成本」操作。",
    option("action", "操作", "概览", "登记或复核", "判定失败"),
    text("order", "原订单号", "ARK-001"),
    num("order_rev", "原订单修订号 · 0 仅指当前修订", 0, 0, 10**9, step=1),
    text("operator", "经办人或复核人代号"),
    text("receipt", "账单号"),
    num("amount", "实扣分", 0, 0, 10**9, step=1),
    text("proof", "单据或失败证据代号"),
)


def run(ctx, d):
    note = ""
    with transaction(ctx) as db:
        if d["action"] in ("登记或复核", "判定失败"):
            version = positive(d.get("order_rev", 0), ctx.v, 0) or ctx.v
            need(
                db.execute(
                    "select 1 from revision where pid=? and v=?", (ctx.pid, version)
                ).fetchone(),
                "指定的原订单修订不存在",
            )
            if d["action"] == "登记或复核":
                note = (
                    f"R{version} " + reconcile(db, ctx.pid, version, d)["state"] + " · "
                )
            else:
                outcome(db, ctx.pid, version, code(d["order"]), False, d["proof"])
        s = summary(db, ctx.pid)
    dump(ctx, "account.json", s)
    cost = s["per_minute"] if s["per_minute"] is not None else "待核"
    elapsed = s["elapsed_p95"] if s["elapsed_count"] else "无样本"
    return result(
        f"{note}合格片每分钟 {cost} 分 · 失败成本 {s['failure_cost']} 分 · 待判定 {s['pending']} 笔 · 决策 P95 {elapsed} 秒",
        [
            dict(
                订单=r["bid"],
                原修订=r["rev"],
                状态=r["state"],
                实扣分=r["paid"],
                预占分=r["held"],
                结论="未发送"
                if r["state"] == "未发送已释放"
                else {None: "待核", 1: "合格", 0: "失败"}[r["ok"]],
            )
            for r in s["rows"][-100:]
        ],
        [
            "经办人代号由本地操作者填写。只含登记账单，不等同供应商确权。决策时长从 meter 提交到本地结论，含人工等待。"
        ],
        summary_data=s,
    )
