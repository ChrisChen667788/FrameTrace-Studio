from ..production import need, result, spec, text, num
from .v500 import code, positive, transaction, now

SPEC = spec(
    "任务预算预占",
    "本地人民币模拟账本，不提交外部任务。首次预占固定该项目总额，各修订共享。金额单位为分。",
    text("order", "唯一请求号", "ORDER-01"),
    text("provider", "供应商代号", "LOCAL"),
    num("limit", "本项目总额 · 分", 10000, 1, 10**9, step=1),
    num("hold", "本单预占 · 分", 800, 1, 10**9, step=1),
)


def schema(db):
    db.execute(
        "create table if not exists ops_cap(pid text primary key, cap integer not null)"
    )
    db.execute(
        """create table if not exists ops_order(pid text not null,code text not null, rev integer not null,provider text not null,hold integer not null,created integer not null,state text not null,paid integer not null default 0,reason text not null default '',closed integer,primary key(pid,code))"""
    )


def balance(db, pid):
    cap = db.execute("select cap from ops_cap where pid=?", (pid,)).fetchone()
    need(cap, "尚未建立本项目预算")
    held, paid = db.execute(
        "select coalesce(sum(case when state='预占' then hold else 0 end),0), coalesce(sum(paid),0) from ops_order where pid=?",
        (pid,),
    ).fetchone()
    return dict(cap=cap[0], held=held, paid=paid, available=cap[0] - held - paid)


def find(db, pid, order):
    return db.execute(
        "select * from ops_order where pid=? and code=?", (pid, order)
    ).fetchone()


def run(ctx, d):
    order = code(d["order"])
    provider = code(d["provider"])
    cap = positive(d["limit"])
    hold = positive(d["hold"])
    with transaction(ctx) as db:
        schema(db)
        db.execute("insert or ignore into ops_cap values(?,?)", (ctx.pid, cap))
        current = balance(db, ctx.pid)
        need(current["cap"] == cap, f"此项目已冻结总预算 {current['cap']} 分")
        prior = find(db, ctx.pid, order)
        if prior:
            need(
                (prior["provider"], prior["hold"], prior["rev"])
                == (provider, hold, ctx.v),
                "同一请求号的供应商、修订或金额不同",
            )
        else:
            need(hold <= current["available"], "可用预算不足")
            db.execute(
                "insert into ops_order(pid,code,rev,provider,hold,created,state) values (?,?,?,?,?,?,?)",
                (ctx.pid, order, ctx.v, provider, hold, now(), "预占"),
            )
        data = balance(db, ctx.pid)
        return result(
            ("沿用原单 · " + prior["state"] if prior else "已记本地预占")
            + f" · 可用 {data['available']} 分",
            [
                {
                    "请求号": order,
                    "供应商": provider,
                    "总额分": cap,
                    "预占分": data["held"],
                    "已结分": data["paid"],
                    "可用分": data["available"],
                }
            ],
            order=order,
            replay=bool(prior),
            **data,
        )
