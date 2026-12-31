"""Append-only per-project receipts and downstream invalidation. Never sign."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing

from ..pipeline_registry.guard import digest, encoded, need, read_json
from ..runtime_next.common import fields, name, number, outcome, vector
from ..runtime_next.ledger import atomic

DEPENDENCIES = {
    "model": {"visuals", "master", "package"},
    "skill": {"script", "visuals", "master", "package"},
    "material": {"script", "visuals", "master", "package", "rights"},
    "build": {"script", "visuals", "master", "package", "rights", "cost"},
    "bill": {"cost", "package"},
    "permit": {"rights", "package"},
}
CAUSES = {
    "refund": "bill",
    "expired": "permit",
    "withdraw": "material",
    "rollback": "build",
}


def checksum(value):
    need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "需要完整 SHA-256")
    return value


def _open(db):
    db.execute("""CREATE TABLE IF NOT EXISTS ft_delivery_history(
    project TEXT NOT NULL, revision INTEGER NOT NULL, binding TEXT UNIQUE NOT NULL,
    snapshot BLOB NOT NULL, PRIMARY KEY(project,revision))""")
    db.execute("""CREATE TABLE IF NOT EXISTS ft_delivery_events(
    event TEXT PRIMARY KEY, project TEXT NOT NULL, revision INTEGER NOT NULL,
    binding TEXT NOT NULL, cause TEXT NOT NULL, proof TEXT NOT NULL)""")


def _apply(db, project, snapshot):
    fields(snapshot, "revision model skill material build bill permit archive")
    revision = number(snapshot["revision"], 1)
    for key in (*DEPENDENCIES, "archive"):
        checksum(snapshot[key])
    binding = digest([project, snapshot])
    existing = db.execute(
        "SELECT binding FROM ft_delivery_history WHERE project=? AND revision=?",
        (project, revision),
    ).fetchone()
    if existing:
        need(existing[0] == binding, "不能覆盖已存修订")
        return
    last = db.execute(
        "SELECT MAX(revision) FROM ft_delivery_history WHERE project=?", (project,)
    ).fetchone()[0]
    need(last is None or revision == last + 1, "须按顺序追加修订")
    db.execute(
        "INSERT INTO ft_delivery_history VALUES (?,?,?,?)",
        (project, revision, binding, encoded(snapshot)),
    )


def _event(db, project, event):
    fields(event, "event project revision subject cause proof")
    need(event["project"] == project and event["cause"] in CAUSES, "撤回范围或原因错误")
    revision = number(event["revision"], 1)
    subject = checksum(event["subject"])
    hit = db.execute(
        "SELECT 1 FROM ft_delivery_history WHERE project=? AND revision=? AND binding=?",
        (project, revision, subject),
    ).fetchone()
    need(hit is not None, "事件与项目修订不匹配")
    key = name(event["event"])
    row = (key, project, revision, subject, event["cause"], checksum(event["proof"]))
    db.execute("INSERT OR IGNORE INTO ft_delivery_events VALUES (?,?,?,?,?,?)", row)
    need(
        tuple(
            db.execute(
                "SELECT * FROM ft_delivery_events WHERE event=?", (key,)
            ).fetchone()
        )
        == row,
        "同号事件发生变更",
    )


def track(db, d):
    fields(d, "project versions events", ["inspect", "claim"])
    project = name(d["project"])
    with atomic(db):
        _open(db)
        for snapshot in vector(d["versions"], 256, 1):
            _apply(db, project, snapshot)
        for event in vector(d["events"], 1024):
            _event(db, project, event)
        records = {}
        for revision, binding, raw in db.execute(
            "SELECT revision,binding,snapshot FROM ft_delivery_history WHERE project=? ORDER BY revision",
            (project,),
        ):
            snapshot = read_json(raw)
            need(
                digest([project, snapshot]) == binding
                and snapshot["revision"] == revision,
                "历史记录校验失败",
            )
            records[revision] = (binding, snapshot)
        latest = max(records)
        index = number(d.get("inspect", latest), 1)
        need(index in records, "查无该修订")
        subject, current = records[index]
        impacted = set()
        invalid = []
        for revision, reason, proof, bound in db.execute(
            "SELECT revision,cause,proof,binding FROM ft_delivery_events WHERE project=? ORDER BY event",
            (project,),
        ):
            need(revision in records and records[revision][0] == bound, "撤回依据失联")
            component = CAUSES[reason]
            # Inherited revoked material must not be laundered by a later revision.
            if records[revision][1][component] == current[component]:
                impacted.update(DEPENDENCIES[component])
                invalid.append({"revision": revision, "reason": reason, "proof": proof})
        prior = records.get(index - 1)
        changed = [
            key for key in DEPENDENCIES if prior and prior[1][key] != current[key]
        ]
        issues = []
        if invalid:
            issues.append("存在关联撤回或迟到费用，请复验受影响产物")
        if index != latest:
            issues.append("历史版本只读，不复用旧结论")
        if "claim" in d and checksum(d["claim"]) != subject:
            issues.append("原凭据未绑定当前项目修订")
    return outcome(
        "修订与撤回关联复查",
        issues,
        binding=subject,
        revision=index,
        latest=latest,
        origin=current,
        changed=changed,
        events=invalid,
        recheck=sorted(impacted),
        issuable=False,
    )


def review(d):
    with closing(sqlite3.connect(":memory:")) as db:
        return track(db, d)


def sample():
    record = {
        "revision": 1,
        **{k: digest([k, "fixture"]) for k in (*DEPENDENCIES, "archive")},
    }
    return {
        "project": "unit7",
        "versions": [
            record,
            record
            | {
                "revision": 2,
                "bill": digest("replacement"),
                "archive": digest("revision2"),
            },
        ],
        "events": [],
    }
