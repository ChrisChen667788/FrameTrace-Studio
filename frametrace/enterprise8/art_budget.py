"""Three independent art services, one atomic reservation in the workspace ledger."""

import re

from ..production import fingerprint, need
from ..studio_ops.v500 import code, positive
from .collab import check_project, now

PROVIDERS = ("codex", "seedream", "minimax")


def schema(db):
    # Kept compatible with n083. There is exactly one project ceiling.
    db.execute(
        "create table if not exists ft8_limit(pid text primary key,cap int,slots int)"
    )
    db.execute(
        """create table if not exists ft8_cost(pid text,rev int,bid text,state text,
           held int,paid int,receipt text,primary key(pid,bid),unique(pid,receipt))"""
    )
    db.execute(
        """create table if not exists art_hold(
           batch text, provider text, bid text unique, scene text, turn integer,
           remote text, primary key(batch,provider), unique(provider,remote))"""
    )


def _load(db, pid, v, batch_id):
    rows = db.execute(
        """select h.provider, h.bid, h.turn, h.scene, h.remote, b.dispatch, b.hold,
           c.state, c.held, c.paid, c.receipt from art_hold h
           join bridge86 b using(bid) join ft8_cost c using(pid,rev,bid)
           where pid=? and rev=? and batch=? order by provider""",
        (pid, v, batch_id),
    ).fetchall()
    need(len(rows) == len(PROVIDERS), "未找到完整三方委托")
    return {r["provider"]: dict(r) for r in rows}


def art_status(store, pid, v, batch_id):
    from .meter import schema as ledger

    with store.tx() as db:
        ledger(db)
        schema(db)
        return _load(db, pid, v, batch_id)


def reserve_art(
    store,
    pid,
    v,
    *,
    scene_digest,
    round_no,
    authorization,
    quotes,
    cap,
    slots,
    plan_id=None,
):
    """Hold all three quotes or none. The caller must verify authorization first."""
    from .meter import schema as ledger, usage

    need(
        type(scene_digest) is str and re.fullmatch("[a-f0-9]{64}", scene_digest),
        "缺少场景摘要",
    )
    need(
        plan_id is None
        or type(plan_id) is str
        and re.fullmatch("[a-f0-9]{64}", plan_id),
        "方案摘要不合法",
    )
    need(type(quotes) is dict and set(quotes) == set(PROVIDERS), "必须同时核准三家报价")
    holds = {k: positive(quotes[k], lo=0) for k in PROVIDERS}
    need(any(holds.values()), "三家均为零报价，请使用无计费路径")
    positive(round_no)
    positive(v)
    positive(cap)
    positive(slots, 100)
    auth = code(authorization)
    batch = fingerprint(["art-v1", pid, v, scene_digest, round_no])
    digest = fingerprint([batch, auth, holds, plan_id])
    bids = {k: "art-" + fingerprint([batch, k])[:40] for k in PROVIDERS}
    with store.tx() as db:
        check_project(db, ("", pid, v))
        ledger(db)
        schema(db)
        db.execute("insert or ignore into ft8_limit values(?,?,?)", (pid, cap, slots))
        old = db.execute(
            "select cap,slots from ft8_limit where pid=?", (pid,)
        ).fetchone()
        need(tuple(old) == (cap, slots), "须沿用已登记的项目额度与并行上限")
        prior = db.execute(
            "select b.digest from art_hold h join bridge86 b using(bid) where h.batch=?",
            (batch,),
        ).fetchall()
        if prior:
            need(
                len(prior) == 3 and all(row[0] == digest for row in prior),
                "同一轮委托已锁定，请核对原授权及报价",
            )
        else:
            need(
                not db.execute(
                    "select 1 from ft8_cost where pid=? and state='争议冻结'", (pid,)
                ).fetchone(),
                "争议未解决",
            )
            for k, bid in bids.items():
                need(
                    not db.execute(
                        "select 1 from ft8_cost where bid=?", (bid,)
                    ).fetchone()
                    and not db.execute(
                        "select 1 from ack where order_id=?", (bid,)
                    ).fetchone(),
                    "工单号冲突",
                )
                db.execute(
                    "insert into ft8_cost values(?,?,?,?,?,0,null)",
                    (pid, v, bid, "预占", holds[k]),
                )
                db.execute(
                    "insert into bridge86 values(?,?,?,?,?,?,?,?)",
                    (pid, v, bid, digest, holds[k], now(), auth, "art_reserved"),
                )
                db.execute(
                    "insert into art_hold values(?,?,?,?,?,null)",
                    (batch, k, bid, scene_digest, round_no),
                )
        used, active = usage(db, pid)
        need(used <= cap and active <= slots, "三方预算或并发不足，整组未新增预占")
        rows = _load(db, pid, v, batch)
        return dict(
            batch_id=batch,
            orders=bids,
            held=sum(r["held"] for r in rows.values()),
            remaining=cap - used,
            duplicate=bool(prior),
        )


def claim_art(store, pid, v, *, batch_id, provider):
    """Single-use claim, committed before dispatch. Never auto-release an unknown."""
    need(provider in PROVIDERS, "未知供应商")
    with store.tx() as db:
        check_project(db, ("", pid, v))
        entry = _load(db, pid, v, batch_id)[provider]
        need(
            entry["dispatch"] == "art_reserved"
            and entry["state"] == "预占"
            and entry["held"] == entry["hold"],
            "已提交或状态异常，请查单",
        )
        need(
            not db.execute(
                "select 1 from ft8_cost where pid=? and state='争议冻结'", (pid,)
            ).fetchone(),
            "争议未解决",
        )
        bid = entry["bid"]
        db.execute("update bridge86 set dispatch='art_unknown' where bid=?", (bid,))
        db.execute(
            "update ft8_cost set state='受理未知' where pid=? and bid=?", (pid, bid)
        )
        return bid


def release_unsent(store, pid, v, batch_id):
    """Free only orders provably never claimed. A prior revision may still finish.

    Uses the same IMMEDIATE transaction as claim_art. Once claimed, even a crash
    before socket creation is ambiguous and cannot be released automatically.
    """
    released = 0
    with store.tx() as db:
        for row in _load(db, pid, v, batch_id).values():
            if (
                row["dispatch"] != "art_reserved"
                or row["state"] != "预占"
                or row["held"] != row["hold"]
                or row["paid"]
                or row["receipt"] is not None
                or row["remote"] is not None
            ):
                continue
            db.execute(
                "update bridge86 set dispatch='art_released' where bid=?",
                (row["bid"],),
            )
            db.execute(
                "update ft8_cost set state='未发送已释放',held=0 where pid=? and rev=? and bid=?",
                (pid, v, row["bid"]),
            )
            released += row["held"]
    return released


def accept_art(store, pid, v, *, batch_id, provider, receipt):
    """Record an adapter request ID. It is not a payment receipt or a quality approval."""
    need(
        provider in PROVIDERS
        and type(receipt) is str
        and re.fullmatch("[A-Za-z0-9._:-]{1,128}", receipt),
        "回执格式错误",
    )
    with store.tx() as db:
        entry = _load(db, pid, v, batch_id)[provider]
        if entry["remote"] == receipt:
            return
        need(
            entry["dispatch"] == "art_unknown" and entry["state"] == "受理未知",
            "此单不在等待受理状态",
        )
        need(
            not db.execute(
                "select 1 from art_hold where provider=? and remote=?",
                (provider, receipt),
            ).fetchone(),
            "该供应商回执已用于其他意图",
        )
        bid = entry["bid"]
        db.execute("update art_hold set remote=? where bid=?", (receipt, bid))
        db.execute("update bridge86 set dispatch='art_accepted' where bid=?", (bid,))
        db.execute(
            "update ft8_cost set state='确认受理' where pid=? and bid=?", (pid, bid)
        )


def art_callbacks(store, pid, v, batch_id):
    # Each callback owns a fresh SQLite transaction, never a shared connection.
    def before_send(provider):
        return claim_art(store, pid, v, batch_id=batch_id, provider=provider)

    def after_accept(provider, receipt):
        accept_art(store, pid, v, batch_id=batch_id, provider=provider, receipt=receipt)

    return dict(before_send=before_send, after_accept=after_accept)
