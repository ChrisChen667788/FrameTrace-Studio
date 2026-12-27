from ..production import spec, text, num, option, need, result, dump
from .v500 import code, positive, transaction

SPEC = spec(
    "预算并发与争议核销",
    "本机工单与 meter CLI 共用预占。旧版独立 CLI 另行核对。未知受理或超预占时冻结款项，直到单据核实。",
    text("order", "订单号", "ARK-001"),
    option(
        "action", "动作", "预占", "受理未知", "确认受理", "实付", "确认未扣款", "查看"
    ),
    num("amount", "本次金额 · 分", 300, 0, 10**9, step=1),
    num("cap", "项目上限 · 分", 2000, 1, 10**9, step=1),
    num("slots", "并行上限", 2, 1, 100, step=1),
    text("receipt", "实付或未扣款凭据编号", ""),
)


def run(ctx, d):
    order = code(d["order"])
    action = d["action"]
    receipt = d["receipt"].strip()
    amount = positive(d["amount"], lo=0)
    cap = positive(d["cap"])
    slots = positive(d["slots"], 100)
    with transaction(ctx) as db:
        db.execute(
            "create table if not exists ft8_limit(pid text primary key,cap int,slots int)"
        )
        db.execute(
            "create table if not exists ft8_cost(pid text,rev int,bid text,state text,held int,paid int,receipt text,primary key(pid,bid),unique(pid,receipt))"
        )
        prev = db.execute(
            "select cap,slots from ft8_limit where pid=?", (ctx.pid,)
        ).fetchone()
        if not prev:
            need(action == "预占", "请先预占")
            db.execute("insert into ft8_limit values(?,?,?)", (ctx.pid, cap, slots))
        else:
            need(tuple(prev) == (cap, slots), "项目额度与并行上限已固定")
        r = db.execute(
            "select * from ft8_cost where pid=? and bid=?", (ctx.pid, order)
        ).fetchone()
        from ..enterprise8.meter import schema, usage

        schema(db)
        if action != "查看":
            need(
                not db.execute(
                    "select 1 from bridge86 where pid=? and bid=?", (ctx.pid, order)
                ).fetchone(),
                "委托已提交，使用账单复核工具核账",
            )
            need(
                not db.execute(
                    "select 1 from bill86 where pid=? and bid=?", (ctx.pid, order)
                ).fetchone(),
                "已有争议或账单，请在账单复核工具继续",
            )
            if receipt:
                need(
                    not db.execute(
                        "select 1 from bill86 where receipt=?", (receipt,)
                    ).fetchone(),
                    "单据已进入复核流程",
                )
        if action == "预占":
            need(
                not db.execute(
                    "select 1 from ft8_cost where pid=? and state='争议冻结'",
                    (ctx.pid,),
                ).fetchone(),
                "请先核实争议",
            )
            need(amount > 0, "预占必须大于零")
            if r:
                need(
                    r["rev"] == ctx.v and r["state"] == "预占" and r["held"] == amount,
                    "原订单已存在，请勿重发",
                )
            else:
                db.execute(
                    "insert into ft8_cost values(?,?,?,?,?,?,?)",
                    (ctx.pid, ctx.v, order, action, amount, 0, None),
                )
        elif action != "查看":
            need(r and r["rev"] == ctx.v, "工单不存在或修订不匹配")
            if action in ("受理未知", "确认受理"):
                need(r["state"] in ["预占", "受理未知", action], "状态不能退回")
                db.execute(
                    "update ft8_cost set state=? where pid=? and bid=?",
                    (action, ctx.pid, order),
                )
            else:
                need(
                    action in ("实付", "确认未扣款") and code(receipt), "请登记账单凭据"
                )
                need(
                    (action == "实付" and amount > 0)
                    or (action == "确认未扣款" and amount == 0),
                    "实付需大于零，确认未扣款金额应为零",
                )
                if r["receipt"]:
                    need(
                        (r["receipt"], r["paid"], r["state"])
                        == (receipt, amount, action),
                        "已按其他凭据结算",
                    )
                else:
                    need(amount <= r["held"], "费用高于预占，须冻结并转人工争议核对")
                    need(
                        not db.execute(
                            "select 1 from ft8_cost where pid=? and receipt=?",
                            (ctx.pid, receipt),
                        ).fetchone(),
                        "凭据已用于其他订单",
                    )
                    db.execute(
                        "update ft8_cost set state=?,held=0,paid=?,receipt=? where pid=? and bid=?",
                        (action, amount, receipt, ctx.pid, order),
                    )
        rows = [
            dict(单号=k, 状态=s, 冻结分=h, 实付分=p)
            for k, s, h, p in db.execute(
                "select bid,state,held,paid from ft8_cost where pid=? order by bid",
                (ctx.pid,),
            )
        ]
        held = sum(r["冻结分"] for r in rows)
        paid = sum(r["实付分"] for r in rows)
        spent, active = usage(db, ctx.pid)
        need(spent <= cap and active <= slots, "预算或并发额度不足")
        dump(
            ctx,
            "bill.json",
            dict(rows=rows, held=held, paid=paid, remaining=cap - held - paid),
        )
    return result(
        f"冻结 {held} 分 · 已付 {paid} 分 · 剩余 {cap - held - paid} 分",
        rows[-100:],
        held=held,
        paid=paid,
        free=cap - held - paid,
    )
