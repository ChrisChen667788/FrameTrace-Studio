"""Shared account bridge. No outbound calls from the browser, no retries of ambiguous POSTs."""

import argparse
import json
import math
import sqlite3
import time
import unicodedata
from contextlib import closing
from pathlib import Path

from ..production import compact, fingerprint, need
from ..studio_ops.v500 import code, positive
from . import ark
from .art_budget import accept_art as accept_art
from .art_budget import art_callbacks as art_callbacks
from .art_budget import art_status as art_status
from .art_budget import claim_art as claim_art
from .art_budget import release_unsent as release_unsent
from .art_budget import reserve_art as reserve_art
from .collab import check_project, now
from .runner import Directory


def schema(db):
    ark.journal(db)
    for sql in (
        """create table if not exists bridge86(pid text,rev int,bid text primary key,digest text,hold int,stamp int,auth text,dispatch text)""",
        """create table if not exists bill86(pid text,rev int,bid text,receipt text unique,amount int,author text,checked text,proof text,stamp int,primary key(pid,bid))""",
        """create table if not exists yield86(pid text,rev int,bid text,ok int,sha text,seconds real,stamp int,ref text,primary key(pid,bid))""",
        """create table if not exists ft8_events(pid text,rev int,bid text,sid text,eid text,digest text,category text,changed int,primary key(pid,rev,bid,eid,digest))""",
    ):
        db.execute(sql)


def art_limits(store, pid):
    """Read the existing ceiling without establishing defaults or reserving funds."""
    with store.tx() as db:
        if not db.execute(
            "select 1 from sqlite_master where name='ft8_limit'"
        ).fetchone():
            return None
        row = db.execute(
            "select cap,slots from ft8_limit where pid=?", (pid,)
        ).fetchone()
        return tuple(row) if row else None


def usage(db, pid):
    """One occupancy rule for n083, direct requests and three-way reservations."""
    return db.execute(
        """select coalesce(sum(held+paid),0),
           coalesce(sum(held>0 or (receipt is null and state in ('预占','受理未知'))),0)
           from ft8_cost where pid=?""",
        (pid,),
    ).fetchone()


def status(db, pid, bid):
    schema(db)
    need(
        db.execute("select 1 from sqlite_master where name='ft8_cost'").fetchone(),
        "请先在预算工具预占",
    )
    row = db.execute(
        "select * from ft8_cost where pid=? and bid=?", (pid, bid)
    ).fetchone()
    need(row, "未找到原始预占")
    return row


def payload(d):
    bid = code(d["order"])
    return ark.plan(bid, d["title"], d["prompt"], d.get("round_no", 1))


def prepare(store, pid, v, d, dispatch=False):
    body = payload(d)
    bid = code(d["order"])
    digest = fingerprint(body)
    with store.tx() as db:
        check_project(db, ("", pid, v))
        row = status(db, pid, bid)
        cap, slots = db.execute(
            "select cap,slots from ft8_limit where pid=?", (pid,)
        ).fetchone()
        spent, used = usage(db, pid)
        need(
            row["rev"] == v
            and row["held"] > 0
            and spent <= cap
            and used <= slots
            and row["state"] in ("预占", "受理未知"),
            "工单已释放、结算、转争议或预算不足",
        )
        need(
            not db.execute(
                "select 1 from ft8_cost where pid=? and state=?", (pid, "争议冻结")
            ).fetchone(),
            "请先核实争议",
        )
        auth = code(d["authorization"])
        prior = db.execute("select * from bridge86 where bid=?", (bid,)).fetchone()
        if prior:
            need(
                (pid, v, digest, auth, row["held"])
                == tuple(prior[k] for k in ("pid", "rev", "digest", "auth", "hold")),
                "委托与授权不匹配",
            )
        else:
            need(
                row["state"] == "预占" and not ark.state(db, bid),
                "委托已被其他流水使用",
            )
        result = dict(
            bid=bid,
            project=pid,
            round_no=d.get("round_no", 1),
            client_event=body["submit"]["events"][0]["id"],
            rev=v,
            digest=digest,
            held=row["held"],
            remaining=cap - spent,
            concurrent=used,
            slots=slots,
            supplier_balance=None,
            wait_seconds=None,
            cancellation="本地停止轮询不会取消委托或退款，未知受理不释放",
            material="只发送标题和指定脱敏文字，不发送项目、图纸、链接、掩码、配音或附件",
            authorization=auth,
            live=False,
        )
        if dispatch:
            need(
                d.get("approval") == fingerprint(result),
                "额度、许可、内容变化或缺少人工核准摘要",
            )
            if not prior:
                db.execute(
                    "insert into bridge86 values(?,?,?,?,?,?,?,?)",
                    (pid, v, bid, digest, row["held"], now(), auth, "pending"),
                )
            db.execute(
                "update ft8_cost set state='受理未知' where pid=? and bid=?", (pid, bid)
            )
        return dict(result, approval=fingerprint(result))


def submit(store, pid, v, d, call, *, retry_rejected=False):
    d = dict(d)
    preview = prepare(store, pid, v, d, True)
    order = preview["bid"]

    def guarded(method, path, body):
        # Never hold the workspace write lock during an HTTP request.
        with store.tx() as db:
            check_project(db, ("", pid, v))
            r = status(db, pid, order)
            need(
                r["state"] == "受理未知"
                and r["held"] == preview["held"]
                and not db.execute(
                    "select 1 from ft8_cost where pid=? and state='争议冻结'", (pid,)
                ).fetchone(),
                "额度、工单状态变化",
            )
        return call(method, path, body)

    with closing(sqlite3.connect(store.root / "workspace.sqlite", timeout=8)) as db:
        # n083 owns the financial ceiling. ack tracks submission attempts across all projects.
        outcome = ark.transact(
            db,
            order,
            payload(d),
            preview["held"],
            10**9,
            guarded,
            round_no=preview["round_no"],
            retry_rejected=retry_rejected,
            return_existing=False,
        )
    return _sync(store, pid, v, order, outcome)


def _sync(store, pid, v, order, outcome):
    with store.tx() as db:
        if outcome[0] == "accepted":
            db.execute(
                "update ft8_cost set state='确认受理' where pid=? and bid=? and state='受理未知'",
                (pid, order),
            )
            db.execute("update bridge86 set dispatch='accepted' where bid=?", (order,))
    return outcome[0]


def _match(db, pid, v, order):
    need(
        db.execute(
            """select 1 from ack a join bridge86 b on a.order_id=b.bid
           where b.pid=? and b.rev=? and b.bid=? and b.digest=a.digest""",
            (pid, v, order),
        ).fetchone(),
        "委托与项目不匹配",
    )


def recover(store, pid, v, order, call):
    """Read-only on the provider. Also recovers a crash between ack and bridge updates."""
    with closing(sqlite3.connect(store.root / "workspace.sqlite", timeout=8)) as db:
        schema(db)
        _match(db, pid, v, order)
        result = ark.recover(db, order, call)
    return _sync(store, pid, v, order, result)


def poll(store, pid, v, order, call):
    with closing(sqlite3.connect(store.root / "workspace.sqlite", timeout=8)) as db:
        schema(db)
        _match(db, pid, v, order)
        sid = ark.sid(ark.state(db, order)[1])
        turn = db.execute(
            "select turn from ark_intent where order_id=?", (order,)
        ).fetchone()
        events = ark.history(db, order, call)
    counts = dict(
        changes=0,
        new=0,
        links=0,
        failed=False,
        accepted_media=False,
        candidates=0,
        references=0,
        excluded=0,
        round_no=turn[0] if turn else None,
        anchored=any(e["scope"] == "anchor" for e in events),
    )
    with store.tx() as db:
        k = (pid, v, order)
        need(
            not db.execute(
                "select 1 from ft8_events where pid=? and rev=? and bid=? and sid<>?",
                (*k, sid),
            ).fetchone(),
            "历史会话冲突",
        )
        for e in events:
            prev = bool(
                db.execute(
                    "select 1 from ft8_events where pid=? and rev=? and bid=? and eid=?",
                    (*k, e["eid"]),
                ).fetchone()
            )
            n = db.execute(
                "insert or ignore into ft8_events values(?,?,?,?,?,?,?,?)",
                (*k, sid, e["eid"], e["digest"], e["category"], int(prev)),
            ).rowcount
            if not n:
                # A previously incomplete page can gain a user-message boundary.
                # Refresh the classification without counting a retransmission.
                db.execute(
                    "update ft8_events set category=? where pid=? and rev=? and bid=? and eid=? and digest=? and category<>?",
                    (e["category"], *k, e["eid"], e["digest"], e["category"]),
                )
            counts["new"] += n
            counts["changes"] += n * prev
            counts["links"] += n * e["link"]
            counts["candidates"] += n * e["has_candidate"]
            counts["references"] += n * e["reference"]
            counts["excluded"] += n * (e["scope"] == "other")
            counts["failed"] |= e["failed"]
    return counts


def watch(store, pid, v, bid, call, rounds, delay=time.sleep):
    for n in range(positive(rounds, 120)):
        pause = min(30, 3 * 2 ** min(n, 4))
        try:
            yield poll(store, pid, v, bid, call)
        except ark.ServiceError as exc:
            if n + 1 == rounds or exc.status not in (429, 503):
                raise
            pause = exc.retry_after or pause
            yield dict(
                history_incomplete=True,
                attempt=n + 1,
                retry_after=pause,
                error=exc.reason,
            )
            if pause > 300:
                return
        except (ValueError, OSError):
            if n + 1 == rounds:
                raise
            yield dict(history_incomplete=True, attempt=n + 1)
        if n + 1 < rounds:
            delay(pause)


def reconcile(db, pid, v, d):
    bid = code(d["order"])
    bill = code(d["receipt"])
    amount = positive(d["amount"], 10**9, 0)
    author = code(d["operator"])
    proof = code(d["proof"])
    r = status(db, pid, bid)
    need(r["rev"] == v, "修订不一致")
    pre = db.execute(
        "select * from bill86 where pid=? and bid=?", (pid, bid)
    ).fetchone()
    if pre:
        need(
            (bill, amount, proof) == (pre["receipt"], pre["amount"], pre["proof"]),
            "账单内容发生变化",
        )
        if pre["checked"]:
            return dict(state=r["state"], paid=r["paid"], duplicate=True)
        need(
            unicodedata.normalize("NFKC", pre["author"]).casefold()
            != unicodedata.normalize("NFKC", author).casefold(),
            "请由另一名复核员签核",
        )
    else:
        # A zero-price member can still time out in a mixed-price reservation.
        # A request ID alone must never release it or create a financial receipt.
        zero_quote = db.execute(
            """select 1 from bridge86 where pid=? and rev=? and bid=? and hold=0
               and dispatch in ('art_reserved','art_unknown','art_accepted')""",
            (pid, v, bid),
        ).fetchone()
        need(not zero_quote or amount == 0, "零报价订单仅可登记未扣款凭据")
        need(
            not r["receipt"]
            and (r["held"] or zero_quote)
            and not db.execute(
                "select 1 from bill86 where receipt=?", (bill,)
            ).fetchone()
            and not db.execute(
                "select 1 from ft8_cost where receipt=?", (bill,)
            ).fetchone(),
            "已结算或账单号复用",
        )
        db.execute(
            "insert into bill86 values(?,?,?,?,?,?,null,?,?)",
            (pid, v, bid, bill, amount, author, proof, now()),
        )
        db.execute(
            "update ft8_cost set state='争议冻结' where pid=? and bid=?", (pid, bid)
        )
        return dict(state="争议冻结", excess=max(amount - r["held"], 0), held=r["held"])
    used = db.execute(
        "select sum(held+paid) from ft8_cost where pid=?", (pid,)
    ).fetchone()[0]
    cap = db.execute("select cap from ft8_limit where pid=?", (pid,)).fetchone()[0]
    need(used - r["held"] + amount <= cap, "实扣超项目上限，保持冻结，须先线下处理")
    state = "实付" if amount else "确认未扣款"
    db.execute("update bill86 set checked=? where pid=? and bid=?", (author, pid, bid))
    db.execute(
        "update ft8_cost set state=?,held=0,paid=?,receipt=? where pid=? and bid=?",
        (state, amount, bill, pid, bid),
    )
    return dict(state=state, paid=amount, duplicate=False)


def outcome(db, pid, v, bid, ok, ref, seconds=0, sha=""):
    row = status(db, pid, bid)
    need(row["rev"] == v and row["receipt"], "请先核实费用")
    data = (pid, v, bid, int(ok), sha, seconds, now(), code(ref))
    prev = db.execute(
        "select * from yield86 where pid=? and bid=?", (pid, bid)
    ).fetchone()
    if prev:
        need(tuple(prev)[:6] == data[:6] and prev["ref"] == data[-1], "业务结论已锁定")
    else:
        db.execute("insert into yield86 values(?,?,?,?,?,?,?,?)", data)


def summary(db, pid):
    schema(db)
    need(
        db.execute("select 1 from sqlite_master where name='ft8_cost'").fetchone(),
        "尚无预算工单",
    )
    rows = [
        dict(r)
        for r in db.execute(
            """select a.bid,a.rev,a.state,a.held,a.paid,(a.receipt is null and a.state!='未发送已释放') unverified,y.ok,y.seconds,y.stamp-b.stamp elapsed
         from ft8_cost a left join yield86 y using(pid,bid) left join bridge86 b using(pid,bid) where a.pid=? order by a.bid""",
            (pid,),
        )
    ]
    active = [r for r in rows if r["state"] != "未发送已释放"]
    unresolved = sum(bool(r["held"] or r["unverified"]) for r in rows)
    paid = sum(r["paid"] for r in rows)
    usable = sum(r["seconds"] for r in rows if r["ok"])
    waits = sorted(
        r["elapsed"] for r in rows if r["elapsed"] is not None and r["elapsed"] >= 0
    )
    return dict(
        rows=rows,
        total=len(rows),
        unsent=len(rows) - len(active),
        pending=sum(r["ok"] is None for r in active),
        unresolved_charges=unresolved,
        unknown_acceptance=sum(r["state"] == "受理未知" for r in rows),
        held=sum(r["held"] for r in rows),
        billing_complete=not unresolved,
        paid=paid,
        failure_cost=sum(r["paid"] for r in rows if r["ok"] == 0),
        seconds=usable,
        per_minute=round(60 * paid / usable, 2)
        if usable and not unresolved and all(r["ok"] is not None for r in active)
        else None,
        elapsed_count=len(waits),
        elapsed_p95=waits[math.ceil(len(waits) * 0.95) - 1] if waits else None,
    )


def main():
    parser = argparse.ArgumentParser(
        description="共享项目工单的可选方舟纯文本桥。发送前先执行 preview 核对。"
    )
    parser.add_argument("mode", choices=["preview", "submit", "watch", "lookup"])
    parser.add_argument("home", type=Path)
    parser.add_argument("job", type=Path)
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--retry-rejected", action="store_true")
    parser.add_argument("--rounds", type=int, default=1)
    a = parser.parse_args()
    store = Directory(a.home)
    d = json.loads(a.job.read_text())
    pid, v, order = code(d["pid"]), positive(d["rev"]), code(d["order"])
    if a.mode == "preview":
        print(compact(prepare(store, pid, v, d)))
        return
    need(a.approve, "请先核准材料、费用及联网")
    if a.mode == "watch":
        for item in watch(store, pid, v, order, ark.remote, a.rounds):
            print(compact(item), flush=True)
    elif a.mode == "submit":
        print(submit(store, pid, v, d, ark.remote, retry_rejected=a.retry_rejected))
    else:
        print(recover(store, pid, v, order, ark.remote))


if __name__ == "__main__":
    main()
