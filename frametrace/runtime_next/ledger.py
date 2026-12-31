"""Reconcile offline receipts in integer minor units. No remote client here."""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from contextlib import closing, contextmanager

from ..pipeline_registry.guard import digest, need
from .common import fields, name, number, outcome, vector


@contextmanager
def atomic(db):
    db.execute("SAVEPOINT ft_runtime")
    try:
        yield
    except BaseException:
        db.execute("ROLLBACK TO ft_runtime")
        raise
    finally:
        db.execute("RELEASE ft_runtime")


def _person(value):
    need(type(value) is str, "复核人须使用本地代号")
    return name(unicodedata.normalize("NFKC", value).strip().casefold())


def _payment(db, key, remote, currency, event):
    fields(event, "event type amount currency remote")
    uid = name(event["event"])
    kind = event["type"]
    need(kind in ("debit", "credit", "refund", "reversal"), "未知的计费事件")
    value = number(event["amount"], 1)
    need(
        name(event["currency"]) == currency and name(event["remote"]) == remote,
        "币种或远端号不符，冻结批次",
    )
    previous = db.execute("SELECT body FROM rt_receipt WHERE eid=?", (uid,)).fetchone()
    body = digest([key, event])
    if previous:
        need(previous[0] == body, "回执冲突，冻结批次")
        return
    db.execute(
        "INSERT INTO rt_receipt VALUES (?,?,?,?,?)", (uid, key, body, kind, value)
    )


def reconcile(db, d):
    fields(
        d,
        "project business round remote currency expected status original observed people events",
    )
    key = digest([name(d["project"]), name(d["business"]), number(d["round"], 1)])
    remote = name(d["remote"])
    currency = name(d["currency"])
    need(currency in ("CNY", "USD", "EUR"), "专用账本未配置该币种")
    expected = number(d["expected"])
    need(d["status"] in ("success", "failure"), "未知订单状态")
    people = [_person(p) for p in vector(d["people"], 2)]
    issues = []
    if len(set(people)) != 2:
        issues.append("请安排两位不同复核员")
    original = d["original"]
    need(
        type(original) is str and re.fullmatch("[0-9a-f]{64}", original),
        "缺少预期文件摘要",
    )
    rebuilt = d["status"] == "success" and original != d["observed"]
    if rebuilt:
        issues.append("缺少成果或摘要已变，需另建修订")
    identity = digest([remote, currency, expected, original, d["status"]])
    with atomic(db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS rt_order (job TEXT PRIMARY KEY, remote TEXT UNIQUE, identity TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS rt_receipt (eid TEXT PRIMARY KEY, job TEXT NOT NULL, body TEXT NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL)"
        )
        db.execute(
            "INSERT OR IGNORE INTO rt_order VALUES (?,?,?)", (key, remote, identity)
        )
        need(
            db.execute("SELECT identity FROM rt_order WHERE job=?", (key,)).fetchone()
            == (identity,),
            "业务轮次或远端号冲突",
        )
        for event in vector(d["events"], 1024):
            _payment(db, key, remote, currency, event)
        totals = {"debit": 0, "credit": 0, "refund": 0, "reversal": 0}
        rows = list(
            db.execute(
                "SELECT kind,amount,body FROM rt_receipt WHERE job=? ORDER BY eid",
                (key,),
            )
        )
        for kind, amount, _ in rows:
            totals[kind] += amount
        net = totals["debit"] - totals["refund"] - totals["reversal"]
        diff = net - expected
        # A matched aggregate without an independent settlement is insufficient.
        if not rows or diff or net != totals["credit"] or net < 0:
            issues.append("计费与到账未核平")
        if d["status"] == "failure" and net:
            issues.append("失败仍扣款，待复核")
    return outcome(
        "本机订单与冲正账本",
        issues,
        job=key,
        net=net,
        difference=diff,
        settled_difference=net - totals["credit"],
        currency=currency,
        totals=totals,
        unique=len(rows),
        frozen=bool(issues),
        rebuild=rebuilt,
        revision=digest([identity, rows]),
    )


def ledger(d):
    with closing(sqlite3.connect(":memory:")) as db:
        return reconcile(db, d)


def example():
    filehash = digest("sample")
    event = {"currency": "CNY", "remote": "S101"}
    return dict(
        project="mine",
        business="brief",
        round=1,
        expected=65,
        status="success",
        original=filehash,
        observed=filehash,
        people=["editor", "auditor"],
        events=[
            event | {"type": t, "event": "e" + str(i), "amount": c}
            for i, (t, c) in enumerate(
                [("debit", 100), ("refund", 25), ("reversal", 10), ("credit", 65)]
            )
        ],
        **event,
    )
