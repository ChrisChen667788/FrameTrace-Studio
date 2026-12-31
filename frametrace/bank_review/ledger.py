"""46. Transactional local reservations, without contacting billing providers.

The one-shot UI replay always uses :memory:. In-process callers can supply a
trusted private SQLite connection and an authorization callback. A request can
never open a caller-specified workspace or approve an actual platform charge.
"""

import sqlite3
from contextlib import closing

from ..advisor.cases_core import digest, enum, integer, items, need, sha, token
from .core import fields
from .roles import active


def initialize(db):
    need(not db.in_transaction, "请在事务外初始化工作单")
    # The same cost and limit shape as n083, in an isolated local rehearsal DB.
    db.executescript("""
        CREATE TABLE IF NOT EXISTS ft8_cost(
            pid TEXT, rev INTEGER, bid TEXT, state TEXT, held INTEGER, paid INTEGER,
            receipt TEXT, PRIMARY KEY(pid,bid), UNIQUE(pid,receipt));
        CREATE TABLE IF NOT EXISTS ft8_limit(pid TEXT PRIMARY KEY,cap INTEGER,slots INTEGER);
        CREATE TABLE IF NOT EXISTS bank46_requests(
            pid TEXT, actor TEXT, request TEXT, resource TEXT, bid TEXT, signature TEXT,
            PRIMARY KEY(pid,actor,request),UNIQUE(pid,resource));
        CREATE TABLE IF NOT EXISTS bank46_events(
            pid TEXT, actor TEXT, event TEXT, bid TEXT, payload TEXT,
            PRIMARY KEY(pid,actor,event));
        CREATE TABLE IF NOT EXISTS bank46_reconciliation(
            pid TEXT,bid TEXT,kind TEXT,document TEXT UNIQUE,proof TEXT UNIQUE,amount INTEGER,
            PRIMARY KEY(pid,bid,kind));
    """)


def account(scope):
    return digest([token(scope["tenant"]), token(scope["project"])])


def apply(db, scope, event, authorize):
    """Acquire the SQLite write lock before checking ownership and budget.

    authorize receives an action name and must check fresh server-side authority.
    No HTTP route may supply this callback, a database pathname, or a principal.
    """
    pid = account(scope)
    actor = token(scope["actor"])
    kind = enum(event["kind"], ("reserve", "query", "uncertain", "settle", "refund"))
    eid = token(event["event"])
    request = token(event["request"])
    rev = integer(scope["revision"], 1)
    base = "kind event request"
    if kind == "reserve":
        fields(event, base + " resource payload amount")
        signature = digest(
            [
                rev,
                token(event["resource"]),
                sha(event["payload"]),
                integer(event["amount"], 1, 10**9),
            ]
        )
    elif kind in ("settle", "refund"):
        fields(event, base + " amount document proof")
        token(event["document"])
        sha(event["proof"])
        integer(event["amount"], 0, 10**9)
    else:
        fields(event, base)
    action = {
        "query": "read",
        "reserve": "submit",
        "uncertain": "submit",
        "settle": "audit",
        "refund": "audit",
    }[kind]
    need(not db.in_transaction, "请先结束已有事务")
    with db:
        db.execute("BEGIN IMMEDIATE")
        need(authorize(action), "无此操作权限")
        read = authorize("read")
        payload = digest(event)
        prior = db.execute(
            "SELECT payload FROM bank46_events WHERE pid=? AND actor=? AND event=?",
            (pid, actor, eid),
        ).fetchone()
        key = (pid, actor, request)
        old = db.execute(
            "SELECT bid,signature FROM bank46_requests WHERE pid=? AND actor=? AND request=?",
            key,
        ).fetchone()
        redacted = {"state": "restricted"}
        if prior and prior[0] != payload:
            return {"state": "conflict"} if read else redacted
        if old and kind == "reserve" and old[1] != signature:
            return {"state": "conflict"} if read else redacted
        if not old and kind != "reserve":
            return {"state": "unknown"} if read else redacted
        if not old:
            if db.execute(
                "SELECT 1 FROM bank46_requests WHERE pid=? AND resource=?",
                (pid, event["resource"]),
            ).fetchone():
                return {"state": "occupied"} if read else redacted
            limit = db.execute(
                "SELECT cap,slots FROM ft8_limit WHERE pid=?", (pid,)
            ).fetchone()
            need(limit, "须先登记预算")
            used, slots = db.execute(
                "SELECT coalesce(sum(held+paid),0),coalesce(sum(held>0),0) FROM ft8_cost WHERE pid=?",
                (pid,),
            ).fetchone()
            need(
                used + event["amount"] <= limit[0] and slots < limit[1],
                "预算或并发上限不足",
            )
            bid = "LOCAL-" + digest([pid, actor, request, signature])[:32]
            db.execute(
                "INSERT INTO bank46_requests VALUES(?,?,?,?,?,?)",
                (*key, event["resource"], bid, signature),
            )
            db.execute(
                "INSERT INTO ft8_cost VALUES(?,?,?,'预占',?,0,NULL)",
                (pid, rev, bid, event["amount"]),
            )
        else:
            bid = old[0]

        def read_row():
            row = db.execute(
                "SELECT state,held,paid,rev FROM ft8_cost WHERE pid=? AND bid=?",
                (pid, bid),
            ).fetchone()
            need(row and rev == row[3], "授权版本不符或缺少预占")
            return row[:3]

        status, held, paid = read_row()
        if not prior:
            if kind == "uncertain":
                need(status in ("预占", "受理未知"), "已对账的订单不得回退到未知")
                db.execute(
                    "UPDATE ft8_cost SET state='受理未知' WHERE pid=? AND bid=?",
                    (pid, bid),
                )
            if kind in ("settle", "refund"):
                amount = event["amount"]
                if kind == "refund":
                    need(
                        status == "已核账" and 0 < amount <= paid,
                        "退款须以已核账单为准",
                    )
                    net = paid - amount
                    next_state = "已退" if not net else "部分退款"
                else:
                    need(
                        status in ("预占", "受理未知") and amount <= held,
                        "重复核销或超过原预占，转人工",
                    )
                    net = amount
                    next_state = "已核账" if amount else "未扣款"
                try:
                    db.execute(
                        "INSERT INTO bank46_reconciliation VALUES(?,?,?,?,?,?)",
                        (pid, bid, kind, event["document"], event["proof"], amount),
                    )
                    db.execute(
                        "UPDATE ft8_cost SET state=?,held=0,paid=?,receipt=? WHERE pid=? AND bid=?",
                        (next_state, net, event["document"], pid, bid),
                    )
                except sqlite3.IntegrityError as e:
                    raise ValueError("单据或证据已使用") from e
            db.execute(
                "INSERT INTO bank46_events VALUES(?,?,?,?,?)",
                (pid, actor, eid, bid, payload),
            )
        need(authorize(action), "处理期间权限已撤回")
        if not read or not authorize("read"):
            return redacted
        status, held, paid = read_row()
        return {
            "state": status,
            "ticket": bid,
            "held": held,
            "paid": paid,
            "created": not old,
            "replay": bool(prior),
        }


def orders(d):
    fields(d, "scope grant events at cap slots")

    def auth(action):
        return active(d["scope"], d["grant"], d["at"], action)

    with closing(sqlite3.connect(":memory:")) as db:
        initialize(db)
        pid = account(d["scope"])
        with db:
            db.execute(
                "INSERT INTO ft8_limit VALUES(?,?,?)",
                (pid, integer(d["cap"], 1, 10**10), integer(d["slots"], 1, 100)),
            )
        log = [apply(db, d["scope"], ev, auth) for ev in items(d["events"])]
        issues = [
            {"step": i, "reason": x["state"]}
            for i, x in enumerate(log, 1)
            if x["state"]
            in ("unknown", "occupied", "conflict", "restricted", "受理未知")
        ]
        return {
            "state": "review" if issues else "simulation",
            "issues": issues,
            "events": log,
            "scope": "isolated_sqlite",
            "external_orders": 0,
        }
