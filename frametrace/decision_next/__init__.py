"""Offline replay of endpoint, routing, recovery and delivery policies.

Every field is a declaration for review. This module has no provider transport
and never grants privileges. The persistent journal uses a caller-owned DB.
"""

import json
import math
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import date
from graphlib import CycleError, TopologicalSorter

from .samples import examples as examples


def check(value, message="请核对必填字段及类型"):
    if not value:
        raise ValueError(message)


def key(v):
    check(type(v) is str and v.strip() == v and 0 < len(v) <= 160 and v.isprintable())
    return v


def seq(items, minimum=1):
    check(type(items) is list and minimum <= len(items) <= 20000)
    return items


def names(items, minimum=1):
    values = [key(x) for x in seq(items, minimum)]
    check(len(values) == len(set(values)), "名称重复")
    return values


def indexed(items):
    rows = seq(items)
    idx = {key(r["id"]): r for r in rows}
    check(len(idx) == len(rows), "记录编号重复")
    return idx


def num(v):
    check(type(v) in (int, float) and 0 <= v <= 1e15)
    return v


def whole(v):
    check(type(v) is int)
    return num(v)


def result(issues, **kwargs):
    return dict(
        state="blocked" if issues else "review",
        issues=issues,
        scope="仅离线复演，未发起执行、身份授权或签收",
        independent_acceptance=False,
        **kwargs,
    )


def endpoints(d):
    active = key(d["endpoint"])
    phase = "unknown"
    log = []
    accepted = {}
    issues = []
    for row in seq(d["events"]):
        check(key(row["endpoint"]) == active, "不得切换端点")
        op = row["op"]
        if op in ("disable", "timeout"):
            phase = "disabled"
            reason = key(row["reason"])
        elif op == "test":
            phase = (
                ("retested" if phase in ("disabled", "retested") else "ready")
                if row["network"] is True and row["business"] is True
                else "disabled"
            )
            reason = (
                "网络与业务均已复测"
                if phase != "disabled"
                else "检查网络与业务就绪状态"
            )
        elif op == "resume":
            if phase != "retested" or row.get("manual") is not True:
                issues.append(f"事件 {len(log) + 1} 缺复测或人工恢复")
                reason = issues[-1]
            else:
                phase, reason = "ready", "已人工恢复"
        elif op in ("enqueue", "query", "return"):
            order = key(row["order"])
            if op == "enqueue" and phase == "ready" and order not in accepted:
                accepted[order] = "inflight"
                reason = "可受理"
            elif op == "return" and accepted.get(order) == "inflight":
                accepted[order] = "received"
                reason = "已接收回执"
            elif op == "query" and order in accepted:
                reason = accepted[order]
            else:
                issues.append(order + " · 无法" + op)
                reason = issues[-1]
        else:
            raise ValueError("未知端点事件")
        log.append({"op": op, "phase": phase, "reason": reason})
    return result(issues, journal=log, orders=accepted, dispatched=0)


axes = ("user", "project", "stage", "evidence", "task")


def scope(r):
    return tuple(key(r[k]) for k in axes)


def rank(d, negative):
    candidates = names(d["ranking"])
    query = scope(d["query"])
    excluded = []
    issues = []
    preferred = []
    for event in seq(d["feedback"], 0):
        value = key(event["candidate"])
        reason = event["reason"]
        check(reason in {"prefer", "wrong", "quality", "style", "budget", "permission"})
        if scope(event) != query or value not in candidates:
            continue
        if reason == "permission":
            issues.append(value + " · 需单独核验权限")
            excluded.append(value)
        elif reason == "prefer":
            preferred.append(value)
        elif negative:
            excluded.append(value)
    order = [x for x in candidates if x not in excluded]
    for value in preferred:
        if value in order:
            order.remove(value)
            order.insert(0, value)
    if not order:
        issues.append("候选不足，请补充证据")
    return result(
        issues,
        original=candidates,
        ranking=order,
        excluded=sorted(set(excluded)),
        recommendation=None if issues else order[0],
        global_bans=[],
        matched_on=axes,
    )


@contextmanager
def _transaction(db):
    # Workbench changes and their correction receipts share one commit.
    if db.in_transaction:
        db.execute("savepoint correction_batch")
        try:
            yield
        except BaseException:
            db.execute("rollback to correction_batch")
            raise
        finally:
            db.execute("release correction_batch")
    else:
        with db:
            db.execute("begin immediate")
            yield


def journal(db, project, events):
    """One append-only batch or no change, even across processes."""
    project = key(project)
    db.execute(
        "create table if not exists correction(pid text, id text, payload text not null, reverses text,primary key(pid,id),unique(pid,reverses))"
    )
    with _transaction(db):
        for row in seq(events):
            id = key(row["id"])
            kind = row["action"]
            check(kind in {"prefer", "edit", "order", "undo"})
            target = None
            if kind == "undo":
                target = key(row["target"])
                ref = db.execute(
                    "select payload from correction where pid=? and id=?",
                    (project, target),
                ).fetchone()
                check(ref, "不存在本项目的原始事件")
                original = json.loads(ref[0])
                check(
                    original["action"] in {"prefer", "edit"},
                    "订单不可本地撤销或退款，撤销事件不可再次反转",
                )
                row = {
                    "id": id,
                    "action": kind,
                    "target": target,
                    "tasks": original["tasks"],
                    "revision": original["revision"],
                    "restore": original["before"],
                }
            else:
                names(row["tasks"])
                whole(row["revision"])
                check("before" in row and "after" in row)
            try:
                db.execute(
                    "insert into correction values(?,?,?,?)",
                    (
                        project,
                        id,
                        json.dumps(row, ensure_ascii=False, allow_nan=False),
                        target,
                    ),
                )
            except sqlite3.IntegrityError as err:
                raise ValueError("重复事件或重复撤销") from err
        rows = [
            json.loads(r[0])
            for r in db.execute(
                "select payload from correction where pid=? order by rowid", (project,)
            )
        ]
    return result([], events=rows, refunded=False)


def undo(d):
    db = sqlite3.connect(":memory:")
    try:
        return journal(db, d["project"], d["events"])
    finally:
        db.close()


def glossary(d):
    from ..advisor.router import restricted_alias

    rows = indexed(d["terms"])
    by_alias = {}
    issues = []
    for name, row in rows.items():
        for k in ("zh", "en", "phonetic", "full"):
            key(row[k])
        for alias in names(row["aliases"]):
            label = unicodedata.normalize("NFKC", alias).casefold()
            check(
                not restricted_alias(label),
                "账号及受限操作不能成为别名",
            )
            by_alias.setdefault(label, []).append(name)
    for alias, opts in by_alias.items():
        if len(opts) > 1:
            issues.append(alias + " · 多种读法 " + "/".join(opts))
    script = []
    for sentence in seq(d["sentences"]):
        locale = sentence["locale"]
        check(locale in ("zh", "en"))
        pieces = []
        for part in seq(sentence["parts"]):
            if isinstance(part, str):
                pieces.append(key(part))
                continue
            alias = unicodedata.normalize("NFKC", key(part["alias"])).casefold()
            opts = by_alias.get(alias, [])
            if len(opts) != 1:
                issues.append("待核读法 " + alias)
                continue
            term = rows[opts[0]]
            pieces.append(term["full"] if term.get("brand") is True else term[locale])
        script.append(
            {"index": len(script) + 1, "locale": locale, "readback": "".join(pieces)}
        )
    return result(
        issues,
        lines=script,
        voices={x: rows[x]["phonetic"] for x in rows},
        audio_checked=False,
    )


def plugins(d):
    modules = indexed(d["plugins"])
    granted = names(d["permissions"], 0)
    fall = names(d["previous"], 0)
    seen = set()
    issues = []
    deps = {}
    for name, r in modules.items():
        deps[name] = names(r["requires"], 0)
        if not set(deps[name]) <= modules.keys():
            issues.append(name + " 缺依赖")
        if not set(names(r["permissions"], 0)) <= set(granted):
            issues.append(name + " 越权")
        if whole(r["epoch"]) != whole(d["epoch"]) or not whole(r["min"]) <= whole(
            d["host"]
        ) <= whole(r["max"]):
            issues.append(name + " 版本不兼容")
        for alias in names(r["aliases"], 0):
            token = unicodedata.normalize("NFKC", alias).casefold()
            if token in seen:
                issues.append(alias + " 别名冲突")
            seen.add(token)
    try:
        order = list(TopologicalSorter(deps).static_order())
    except CycleError:
        issues.append("循环依赖")
        order = []
    return result(
        issues,
        active=fall if issues else order,
        isolated=list(modules) if issues else [],
        rollback=fall,
    )


def access(d):
    grants = indexed(d["grants"])
    issues = []
    audit = []
    for r in seq(d["requests"]):
        key(r["recipient"])
        g = grants.get(key(r["grant"]))
        channel = r["channel"]
        check(channel in ("file", "callback", "invite", "feishu"))
        permit = (
            g
            and g["revoked"] is False
            and all(
                key(r[k]) == key(g[k])
                for k in ("tenant", "project", "recipient", "role")
            )
            and whole(r["epoch"]) == whole(g["epoch"])
            and channel in names(g["channels"])
            and key(r["op"]) in names(g["operations"])
        )
        if not permit:
            issues.append("拒绝请求 " + str(len(audit) + 1))
        fields = names(g["fields"]) if permit else []
        check(
            set(fields) <= {"title", "duration", "revision", "summary"},
            "字段不在交付清单",
        )
        audit.append(
            {
                "channel": channel,
                "allowed": bool(permit),
                "projection": {f: r["data"][f] for f in fields},
            }
        )
    return result(issues, audit=audit, sent=0)


def migrate(d):
    inventory = set(names(d["available"], 0))
    rows = indexed(d["projects"])
    issues = []
    plan = []
    for name, p in rows.items():
        config = {}
        for which in ("current", "target"):
            c = p[which]
            check(c["theme"] in ["dark", "light"] and c["locale"] in ["zh", "en"])
            config[which] = {
                "theme": c["theme"],
                "locale": c["locale"],
                "schema": whole(c["schema"]),
            }
        if config["target"]["schema"] > whole(d["host"]):
            issues.append(name + " 目标版本过高")
        needed = names(p["dependencies"], 0)
        check(
            all(re.fullmatch(r"[\w.-]+@[0-9a-f]{64}", x) for x in needed),
            "缺少固定依赖摘要",
        )
        issues.extend(
            name + " 缺少 " + item for item in needed if item not in inventory
        )
        plan.append(
            {
                "id": name,
                "dependencies": needed,
                "restore": config["current"],
                "install": config["target"],
            }
        )
    return result(issues, ready=[] if issues else plan, applied=False)


def expiry(d):
    permits = indexed(d["permits"])
    assets = indexed(d["assets"])
    affected = {}
    issues = []
    if "score_receipt" in d:
        from ..score.proof import rights_issues

        issues, affected = rights_issues(d, permits, assets)
    stages = ["queue", "review", "export"]
    for name, r in assets.items():
        lic = permits[key(r["license"])]
        check(
            lic["kind"] == r["kind"]
            and lic["kind"] in ("music", "image", "voice", "seat", "knowledge")
        )
        days = whole(lic["days"])
        check(0 < days <= 365, "许可时限应在 1–365 天")
        at = [date.fromisoformat(r[k]).toordinal() for k in stages]
        check(at == sorted(at), "时间倒置")
        failed = [
            s
            for s, t in zip(stages, at)
            if not 0 <= t - date.fromisoformat(lic["from"]).toordinal() < days
            or key(r["region"]) not in names(lic["regions"])
            or lic.get("revoked") is not False
            or (s == "export" and lic["export"] is not True)
        ]
        if failed:
            issues.append(name + " 许可失败 · " + ",".join(failed))
            for deliverable in names(r["outputs"]):
                group = affected.setdefault(deliverable, [])
                if "score_receipt" not in d or name not in group:
                    group.append(name)
    return result(issues, recheck=affected)


def shadow(d):
    paths = ["rule", "retrieval", "jev", "human"]
    groups = {}
    issues = []
    metrics = {
        p: {"correct": 0, "errors": 0, "abstain": 0, "missing": 0, "brier": 0.0}
        for p in paths
    }
    gains = loss = 0
    for name, row in indexed(d["tasks"]).items():
        domain = key(row["domain"])
        groups[domain] = groups.get(domain, 0) + 1
        expected = key(row["answer"])
        candidates = names(row["options"])
        ok = {}
        for p in paths:
            item = row[p]
            pred = item["choice"]
            prob = num(item["confidence"])
            check(prob <= 1)
            m = metrics[p]
            if (
                item["version"] != d["versions"][p]
                or num(item["ms"]) > whole(d["timeout"])
                or item["authorized"] is not True
                or pred is not None
                and pred not in candidates
            ):
                issues.append(name + " · " + p + " 模型、范围或时限异常")
            ok[p] = pred == expected and expected in candidates
            m["correct"] += int(ok[p])
            m["missing"] += int(expected not in candidates)
            m["abstain"] += int(pred is None)
            m["errors"] += int(pred is not None and not ok[p])
            m["brier"] += (prob - int(ok[p])) ** 2
        gains += int(ok["jev"] and not ok["rule"])
        loss += int(ok["rule"] and not ok["jev"])
    n = sum(groups.values())
    for m in metrics.values():
        m["brier"] = round(m["brier"] / n, 6)
    if len(groups) != 4 or min(groups.values()) < 50:
        issues.append("缺四域各 50 题")
    # Conservative paired bound under the sign-test null, not an approval.
    upper = math.exp(-(max(0, gains - loss) ** 2) / (2 * max(gains + loss, 1)))
    if upper >= 0.05 or metrics["jev"]["errors"] > metrics["rule"]["errors"]:
        issues.append("未证明改善")
    return result(
        issues,
        metrics=metrics,
        domains=groups,
        wins=gains,
        losses=loss,
        p_upper_bound=upper,
        executed=False,
        promoted=False,
    )


def run(n, data):
    functions = {
        81: endpoints,
        82: lambda d: rank(d, False),
        83: lambda d: rank(d, True),
        84: undo,
        85: glossary,
        86: plugins,
        87: access,
        88: migrate,
        89: expiry,
        90: shadow,
    }
    try:
        return functions[n](data)
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as err:
        raise ValueError("缺少有效字段，参考本工序示例") from err
