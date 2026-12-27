from ..production import result, expect, need, spec, option, text, num, toggle
from .v500 import code, positive, transaction, now
from .v502 import find, schema, balance

SPEC = spec(
    "结算与预算释放",
    "按人工核验记录更新本地账本。只记账，不扣款、不取消外部订单。结算或撤单后原请求号不可再预占。",
    text("order", "原请求号", "ORDER-01", from_op="v502", from_key="data.order"),
    option("action", "操作", "结算", "撤单"),
    num("amount", "账单实付 · 分", 600, 0, 10**9, step=1),
    text("reason", "账单依据或撤单原因"),
    toggle("checked", "已独立核对原订单与结算依据"),
)


def run(ctx, d):
    order = code(d["order"])
    action = d["action"]
    amount = positive(d["amount"], lo=0)
    reason = expect(d["reason"], 160)
    need(d["checked"] is True and action in ("结算", "撤单"), "请复核本次操作")
    need(action != "撤单" or amount == 0, "撤单实付应为 0，如有费用请按结算处理")
    with transaction(ctx) as db:
        schema(db)
        r = find(db, ctx.pid, order)
        need(r, "找不到原始预占请求")
        repeat = r["state"] != "预占"
        if repeat:
            need(
                (r["state"], r["paid"], r["reason"]) == (action, amount, reason),
                "原单已关闭，不能更改金额、操作或依据",
            )
        else:
            need(amount <= r["hold"], "实付超过预占，停止本地结算")
            db.execute(
                "update ops_order set state=?,paid=?,reason=?,closed=? where pid=? and code=?",
                (action, amount, reason, now(), ctx.pid, order),
            )
        status = balance(db, ctx.pid)
    return result(
        ("沿用原记录" if repeat else "本地" + action + "完成")
        + f" · 可用 {status['available']} 分",
        [
            {
                "单号": order,
                "修订": r["rev"],
                "供应商": r["provider"],
                "原预占分": r["hold"],
                "确认分": amount,
                "本次新增释放分": 0 if repeat else r["hold"] - amount,
            }
        ],
        order=order,
        replay=repeat,
        **status,
    )
