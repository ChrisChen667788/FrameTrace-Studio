"""Redaction by projection. Lifetime checks are repeated under a write lock."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from ..pipeline_registry.catalog import STEPS
from ..pipeline_registry.guard import digest, need
from .common import fields, flag, name, number, outcome, vector
from .ledger import atomic


def diagnostics(d):
    fields(d, "channel events")
    channel = d["channel"]
    need(channel in ("debug", "metrics", "finance", "team"), "导出渠道未登记")
    rows = []
    counts = {}
    for i, e in enumerate(vector(d["events"], 256, 1), 1):
        # Descriptive context may contain sensitive data. Do not copy it into any sink.
        fields(e, "stage state ms cents", ["context", "slot"])
        stage = e["stage"]
        state = e["state"]
        need(
            stage in STEPS
            and state in ("timeout", "denied", "ok", "offline", "invalid"),
            "未知环节或状态",
        )
        ms = number(e["ms"], 0, 3600000)
        cents = number(e["cents"])
        if "slot" in e:
            number(e["slot"], 1, 1000)
        if channel == "metrics":
            key = (stage, state)
            counts[key] = counts.get(key, 0) + 1
            continue
        item = {"sequence": i, "stage": stage, "state": state}
        if channel == "debug":
            item.update(ms=ms, slot=e.get("slot"))
        elif channel == "finance":
            item.update(cents=cents)
        rows.append(item)
    if channel == "metrics":
        rows = [
            {"stage": s, "state": t, "count": n} for (s, t), n in sorted(counts.items())
        ]
    return outcome("脱敏诊断导出", channel=channel, rows=rows)


CLOCKS = ("object", "input_url", "output_url", "retention")
ACTIONS = {
    "send": ("retention", "object", "input_url"),
    "fetch": ("retention", "output_url"),
    "reuse": ("retention", "object"),
    "read": ("retention",),
}


def _inspect(d):
    fields(
        d,
        "project batch revision material prefs action revoked clocks now commit",
        ["expected"],
    )
    name(d["project"])
    name(d["batch"])
    name(d["material"])
    name(d["prefs"])
    number(d["revision"], 1)
    flag(d["revoked"])
    fields(d["clocks"], " ".join(CLOCKS))
    for val in d["clocks"].values():
        number(val, 0, 2**40)
    number(d["now"], 0, 2**40)
    number(d["commit"], d["now"], 2**40)
    need(d["action"] in ACTIONS, "未知的本地预检")
    return digest(
        {k: v for k, v in d.items() if k not in ("now", "commit", "expected")}
    )


def _issues(d, stamp, t):
    issues = []
    if d.get("expected", stamp) != stamp:
        issues.append("材料、偏好或修订变化，需重评")
    if d["revoked"]:
        issues.append("材料已撤回")
    issues.extend(k + " 已过期" for k in ACTIONS[d["action"]] if d["clocks"][k] <= t)
    return issues


def review(d):
    stamp = _inspect(d)
    initial = _issues(d, stamp, d["now"])
    later = _issues(d, stamp, d["commit"])
    return outcome(
        "四类期限预检",
        later,
        precheck=initial,
        binding=stamp,
        expired=[k for k in CLOCKS if d["clocks"][k] <= d["commit"]],
        renew=[
            k
            for k in ("input_url", "output_url")
            if k in ACTIONS[d["action"]]
            and d["clocks"][k] <= d["commit"]
            and not d["revoked"]
            and d["clocks"]["retention"] > d["commit"]
            and (k != "input_url" or d["clocks"]["object"] > d["commit"])
        ],
    )


def save_preview(db, expected, read_current, clock, compute):
    """Host adapters supply fresh state and time. No browser-supplied callbacks."""
    d = read_current(db)
    need(
        _inspect(d) == expected and not _issues(d, expected, clock()),
        "开始前预检未通过",
    )
    result = compute()
    with atomic(db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS rt_review(binding TEXT PRIMARY KEY,proof TEXT)"
        )
        db.execute("INSERT INTO rt_review VALUES(?,?)", (expected, digest(result)))
        d = read_current(db)
        need(
            _inspect(d) == expected and not _issues(d, expected, clock()),
            "保存前预检未通过",
        )
    return result


def expire(d):
    result = review(d)
    if not result["issues"]:
        # In-memory transaction validates the same code path as the host adapter.
        times = iter((d["now"], d["commit"]))
        with closing(sqlite3.connect(":memory:")) as db:
            save_preview(
                db, result["binding"], lambda _: d, lambda: next(times), lambda: result
            )
    return result


def examples():
    return {
        79: {
            "channel": "debug",
            "events": [
                {
                    "stage": "render",
                    "state": "timeout",
                    "ms": 9000,
                    "cents": 0,
                    "slot": 3,
                    "context": {"description": "仅本机可见"},
                }
            ],
        },
        80: {
            "project": "mine",
            "batch": "r2",
            "revision": 3,
            "material": "paper3",
            "prefs": "v1",
            "action": "send",
            "revoked": False,
            "clocks": {
                "object": 120,
                "input_url": 100,
                "output_url": 200,
                "retention": 300,
            },
            "now": 85,
            "commit": 90,
        },
    }


def reserve_once(
    db,
    broker,
    *,
    project,
    stage,
    adapter,
    grant,
    approved,
    model_available,
    remaining,
    price,
    enabled=True,
):
    """Record a one-use dry-run permit before mounting a host-provided reference.

    No bearer value leaves this function. A mounted reference is *not* an API
    entitlement. Host callers must still obtain live approval separately.
    """
    name(project)
    name(grant)
    need(stage in STEPS, "工序未登记")
    fields(adapter, "id version address auth_ref")
    key = digest([project, stage, adapter, grant, price])
    if not flag(enabled):
        return outcome("按次授权预检", ["工序停用"], route="stop")
    if (
        not flag(approved)
        or not flag(model_available)
        or number(price) > number(remaining)
    ):
        return outcome("按次授权预检", ["授权、模型或额度不足"], route="local")
    with atomic(db):
        db.execute(
            "CREATE TABLE IF NOT EXISTS rt_grant(uid TEXT PRIMARY KEY,binding TEXT NOT NULL,state TEXT NOT NULL)"
        )
        cursor = db.execute(
            "INSERT OR IGNORE INTO rt_grant VALUES(?,?,'pending')",
            (digest([project, grant]), key),
        )
        if not cursor.rowcount:
            return outcome("按次授权预检", ["授权已使用"], route="local")
        try:
            headers = broker.mount(project, stage, adapter)
            need(set(headers) == {"Authorization"}, "缺少绑定")
            mounted = True
        except ValueError:
            mounted = False
        db.execute(
            "UPDATE rt_grant SET state=? WHERE binding=?",
            ("mounted" if mounted else "denied", key),
        )
    return outcome(
        "按次授权预检",
        [] if mounted else ["本机引用失效"],
        route="preview" if mounted else "local",
    )
