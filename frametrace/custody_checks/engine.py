"""A local SQLite handoff ledger. Keep it separate from production signatures.

Use a private, trusted connection. An organizational project requires a fresh
enterprise8 Authorization obtained from the current request by the host; a name
from a client or a teaching JSON operation is never such an authorization.
"""

import json
from dataclasses import dataclass

from ..advisor.cases_core import digest, enum, integer, need, sha, token
from ..bank_review.core import code, decode, fields

ROLES = {
    "maker": {
        "submit",
        "edit",
        "adopt",
        "proposal",
        "confirm",
        "history",
        "queue",
        "note",
        "read",
        "receipt",
    },
    "owner": {
        "invite",
        "withdraw",
        "disable",
        "release",
        "return",
        "reopen",
        "assign",
        "cancel",
        "history",
        "note",
        "read",
        "notify",
        "lost",
        "receipt",
        "issue",
    },
    "worker": {"result", "heartbeat"},
    "engineering": {"review", "return", "history", "note", "read", "receipt"},
    "appearance": {"review", "return", "history", "note", "read", "receipt"},
}


@dataclass(frozen=True)
class Session:
    tenant: str
    project: str
    actor: str
    epoch: int
    authorization: object = None


def initialize(db):
    need(not db.in_transaction, "请在事务外初始化")
    # The host can pre-attach a separate SQLite object database as 'objects'.
    # Require disk-backed rollback journals for an atomic multi-database commit.
    schemas = {r[1]: r[2] for r in db.execute("PRAGMA database_list")}
    prior = db.execute(
        "SELECT 1 FROM sqlite_master WHERE name='custody_layout'"
    ).fetchone()
    separate = "objects" in schemas
    if prior:
        stored = db.execute("SELECT separate FROM custody_layout").fetchone()[0]
        need(stored == separate, "对象库挂载方式变化，请先恢复原布局")
    if separate:
        need(schemas["objects"] and schemas["main"], "分库事务需本机持久库")
        need(
            not db.execute(
                "SELECT 1 FROM main.sqlite_master WHERE name='custody_blob'"
            ).fetchone(),
            "请先迁移内嵌对象",
        )
        for schema in ("main", "objects"):
            mode = db.execute(f"PRAGMA {schema}.journal_mode").fetchone()[0]
            need(mode in ("delete", "persist", "truncate"), "分库事务需要回滚日志")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS custody_project(
      tenant TEXT, project TEXT, organizational INTEGER, state TEXT,
      PRIMARY KEY(tenant,project));
    CREATE TABLE IF NOT EXISTS custody_layout(singleton INTEGER PRIMARY KEY CHECK(singleton=1),separate INTEGER);
    CREATE TABLE IF NOT EXISTS custody_audit(
      seq INTEGER PRIMARY KEY, tenant TEXT, project TEXT, actor TEXT, operation TEXT,
      stamp INTEGER, allowed INTEGER, request_sha TEXT, projection_sha TEXT);
    """)

    with db:
        db.execute("INSERT OR IGNORE INTO custody_layout VALUES(1,?)", (int(separate),))
        schema = "objects" if separate else "main"
        db.execute(
            f"CREATE TABLE IF NOT EXISTS {schema}.custody_blob(tenant TEXT,project TEXT,sha TEXT,body BLOB,PRIMARY KEY(tenant,project,sha))"
        )


class Denied(ValueError):
    """Valid request denied by policy or current review state."""


def require(condition):
    if not condition:
        raise Denied("岗位、时间、修订或领取条件不符")


def store(db, key, body):
    h = code(body)
    db.execute("INSERT OR IGNORE INTO custody_blob VALUES(?,?,?,?)", (*key, h, body))
    return h


def create(db, tenant, project, members, body, *, organizational=False):
    key = token(tenant), token(project)
    need(
        type(organizational) is bool
        and type(members) is dict
        and 1 <= len(members) <= 200,
        "成员设置异常",
    )
    need(type(body) is bytes and 0 < len(body) <= 1024**2, "请提供一份本地对象")
    need(not db.in_transaction, "请在事务外创建项目")
    roles = {}
    for user, role in members.items():
        roles[token(user)] = {"role": enum(role, ROLES), "epoch": 1, "active": True}
    with db:
        db.execute("BEGIN IMMEDIATE")
        h = store(db, key, body)
        state = {
            "revision": 1,
            "revisions": [h],
            "sha": h,
            "members": roles,
            "phase": "preview",
            "writer": None,
            "clock": 0,
            "reviews": {},
            "issued": {},
            "notes": [],
            "jobs": {},
            "copies": {},
            "branches": [],
            "invites": {},
            "proposals": {},
        }
        db.execute(
            "INSERT INTO custody_project VALUES(?,?,?,?)",
            (*key, int(organizational), json.dumps(state)),
        )


def verify(session, org, s):
    m = s["members"].get(session.actor)
    require(m and m["active"] and m["epoch"] == session.epoch)
    role = m["role"]
    grant = session.authorization
    require(org == bool(grant))
    if org:
        from fastapi import HTTPException

        from ..enterprise8.identity import Authorization

        require(isinstance(grant, Authorization))
        try:
            current = grant.check()
        except HTTPException as exc:
            raise Denied("组织授权已变化") from exc
        r = grant.rule
        require(r in current.bindings)
        require(s.get("policy_digest") == grant.policy_digest)
        require(s.get("issuer") == grant.principal.provider.issuer)
        claim = r.review_scope if r.role == "review" else r.role
        require(
            (r.tenant, r.pid, r.name, claim)
            == (session.tenant, session.project, session.actor, role)
        )
        # Bind an imported account to its organization identity, not just a display name.
        identity = r.identity(grant.principal.provider.issuer)
        require(m.get("identity") == identity)
    return role


def provision_binding(db, grant):
    """Host-only enrollment, using a current enterprise8 rule and an existing local seat."""
    from ..enterprise8.identity import Authorization

    need(isinstance(grant, Authorization) and not db.in_transaction, "需要组织授权对象")
    r = grant.rule
    key = r.tenant, r.pid
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT state FROM custody_project WHERE tenant=? AND project=? AND organizational=1",
            key,
        ).fetchone()
        require(row)
        s = json.loads(row[0])
        s.setdefault("policy_digest", grant.policy_digest)
        s.setdefault("issuer", grant.principal.provider.issuer)
        user = s["members"].get(r.name)
        require(user and not user.get("identity"))
        user["identity"] = r.identity(grant.principal.provider.issuer)
        user["until"] = r.until
        verify(Session(*key, r.name, user["epoch"], grant), True, s)
        db.execute(
            "UPDATE custody_project SET state=? WHERE tenant=? AND project=?",
            (json.dumps(s), *key),
        )


def invalidate(s):
    s["reviews"] = {}
    s["invites"] = {}
    for proposal in s["proposals"].values():
        proposal["used"] = True
    for job in s["jobs"].values():
        if job["status"] in ("waiting", "leased"):
            job["status"] = "cancelled"
    for ticket in s["issued"].values():
        ticket["closed"] = True


def edit(s, user, h):
    invalidate(s)
    s["revisions"].append(h)
    s.update(phase="preview", revision=s["revision"] + 1, sha=h, writer=user)


def head(s):
    return {"revision": s["revision"], "sha": s["sha"], "phase": s["phase"]}


def member(s, user):
    m = s["members"].get(user)
    require(m and m["active"])
    if "policy_digest" in s:
        require(m.get("identity") and s["clock"] < m.get("until", 0))
    return m


def stamp(s, user):
    m = member(s, user)
    return [user, m["role"], m["epoch"]]


def current(s, record):
    return record["revision"] == s["revision"] and record["sha"] == s["sha"]


def covers(s, record):
    return current(s, record) and record["person"] == stamp(s, record["person"][0])


def transition(db, key, s, user, role, e, now):
    op = e["op"]

    def valid(required=""):
        fields(e, "op " + required)

    def bound():
        require(
            integer(e["revision"], 1) == s["revision"] and sha(e["sha"]) == s["sha"]
        )

    subject = stamp(s, user)
    target = {"revision": s["revision"], "sha": s["sha"], "person": subject}
    if op == "history":
        valid()
        return {
            **head(s),
            "notes": s["notes"],
            "branches": s["branches"],
            "read_only": True,
        }
    if op == "invite":
        valid("recipient role expires")
        to = token(e["recipient"])
        require(to not in s["members"] and to not in s["invites"])
        invited = enum(e["role"], ("maker", "worker", "engineering", "appearance"))
        s["invites"][to] = {
            **target,
            "role": invited,
            "expires": integer(e["expires"], now + 1, now + 3600),
        }
    elif op == "disable":
        valid("recipient")
        to = token(e["recipient"])
        require(to != user)
        m = member(s, to)
        m.update(active=False, epoch=m["epoch"] + 1)
        invalidate(s)
        if s["phase"] == "released":
            s["phase"] = "withdrawn"
    elif op == "note":
        valid("revision sha frame note")
        bound()
        s["notes"].append(
            {**target, "frame": integer(e["frame"], 0, 10**9), "note": token(e["note"])}
        )
    elif op == "edit":
        valid("revision sha body")
        revision = integer(e["revision"], 1)
        previous = sha(e["sha"])
        require(revision <= s["revision"] and s["revisions"][revision - 1] == previous)
        h = store(db, key, decode(e["body"]))
        if revision != s["revision"] or previous != s["sha"]:
            s["branches"].append(
                {
                    "base": revision,
                    "base_sha": previous,
                    "actor": user,
                    "fork_sha": h,
                    "head": s["sha"],
                }
            )
            return {
                "state": "fork",
                "branch": len(s["branches"]),
                "head": s["sha"],
                "fork": h,
            }
        require(h != previous)
        edit(s, user, h)
    elif op == "adopt":
        valid("revision sha branch fork_sha")
        bound()
        index = integer(e["branch"], 1) - 1
        require(index < len(s["branches"]))
        fork = s["branches"][index]
        h = sha(e["fork_sha"])
        require(
            fork["actor"] == user
            and not fork.get("adopted")
            and fork["fork_sha"] == h
            and h != s["sha"]
        )
        record = db.execute(
            "SELECT body FROM custody_blob WHERE tenant=? AND project=? AND sha=?",
            (*key, h),
        ).fetchone()
        require(record and code(record[0]) == h)
        edit(s, user, h)
        fork["adopted"] = s["revision"]
    elif op == "submit":
        valid("revision sha")
        bound()
        require(s["phase"] in ("preview", "returned") and s["writer"] in (None, user))
        s.update(phase="pending", writer=user, reviews={})
    elif op == "review":
        valid("revision sha severity evidence")
        bound()
        require(s["phase"] == "pending" and s["writer"] != user)
        severity = enum(e["severity"], ("none", "minor", "major", "critical"))
        s["reviews"][role] = {
            **target,
            "severity": severity,
            "evidence": sha(e["evidence"]),
        }
    elif op in ("return", "withdraw", "reopen"):
        valid("revision sha")
        bound()
        before, after = {
            "return": ("pending", "returned"),
            "withdraw": ("released", "withdrawn"),
            "reopen": ("withdrawn", "preview"),
        }[op]
        require(s["phase"] == before)
        invalidate(s)
        s["phase"] = after
    elif op == "release":
        valid("revision sha evidence")
        bound()
        require(s["phase"] == "pending" and s["writer"] != user)
        member(s, s["writer"])
        for side in ["engineering", "appearance"]:
            vote = s["reviews"].get(side)
            require(vote and covers(s, vote) and vote["severity"] == "none")
        s["reviews"]["manufacturing_review"] = {
            **target,
            "evidence": sha(e["evidence"]),
        }
        s["phase"] = "released"
    elif op == "issue":
        valid("revision sha recipient expires ticket")
        bound()
        require(s["phase"] == "released")
        tid = token(e["ticket"])
        require(tid not in s["issued"])
        recipient = stamp(s, token(e["recipient"]))
        require("read" in ROLES[recipient[1]])
        s["issued"][tid] = {
            **target,
            "recipient": recipient,
            "offset": 0,
            "closed": False,
            "expires": integer(e["expires"], now + 1, now + 3600),
        }
    elif op == "read":
        valid("ticket offset count")
        tid = token(e["ticket"])
        ticket = s["issued"].get(tid)
        require(
            ticket
            and not ticket["closed"]
            and now < ticket["expires"]
            and s["phase"] == "released"
        )
        require(covers(s, ticket) and ticket["recipient"] == subject)
        member(s, s["writer"])
        for side in ("engineering", "appearance", "manufacturing_review"):
            vote = s["reviews"].get(side)
            require(vote and covers(s, vote))
        start = integer(e["offset"])
        require(start == ticket["offset"])
        count = integer(e["count"], 1, 65536)
        row = db.execute(
            "SELECT body FROM custody_blob WHERE tenant=? AND project=? AND sha=?",
            (*key, s["sha"]),
        ).fetchone()
        require(row and code(row[0]) == s["sha"])
        part = row[0][start : start + count]
        require(part)
        ticket["offset"] += len(part)
        ticket["closed"] = ticket["offset"] == len(row[0])
        copy = s["copies"].setdefault(
            tid, {**target, "bytes": 0, "status": "outstanding"}
        )
        copy["bytes"] = ticket["offset"]
        return {
            "state": "complete" if ticket["closed"] else "partial",
            "offset": ticket["offset"],
            "bytes": part,
            "revision": s["revision"],
        }
    elif op in ("notify", "lost", "receipt"):
        valid("ticket evidence")
        tid = token(e["ticket"])
        record = s["copies"].get(tid)
        require(record and s["issued"][tid]["closed"])
        if op == "receipt":
            require(
                subject == record["person"] and record["status"] in ("notified", "lost")
            )
            status = "acknowledged"
        else:
            require(
                record["status"] == ("outstanding" if op == "notify" else "notified")
            )
            status = "notified" if op == "notify" else "lost"
        record.update(status=status)
        record[op] = sha(e["evidence"])
        return {"state": status, "recalled": False, "bytes": record["bytes"]}
    elif op == "proposal":
        valid("revision sha window nonce body")
        bound()
        nonce = token(e["nonce"])
        require(nonce not in s["proposals"])
        h = store(db, key, decode(e["body"]))
        require(h != s["sha"])
        s["proposals"][nonce] = {
            **target,
            "phase": s["phase"],
            "window": token(e["window"]),
            "new": h,
            "expires": now + 120,
            "used": False,
        }
        return {"state": "confirm", "preview_sha": h}
    elif op == "confirm":
        valid("nonce window preview_sha")
        p = s["proposals"].get(token(e["nonce"]))
        require(
            p
            and p["phase"] == s["phase"]
            and not p["used"]
            and now < p["expires"]
            and covers(s, p)
            and p["person"] == subject
        )
        require(token(e["window"]) == p["window"] and sha(e["preview_sha"]) == p["new"])
        p["used"] = True
        edit(s, user, p["new"])
    elif op == "queue":
        valid("revision sha job")
        bound()
        jid = token(e["job"])
        require(jid not in s["jobs"])
        s["jobs"][jid] = {**target, "status": "waiting", "seq": 0}
    else:
        return dispatch(db, key, s, user, e, now)
    return head(s)


def dispatch(db, key, s, user, e, now):
    op = e["op"]
    job = s["jobs"].get(token(e["job"]))
    require(job and covers(s, job))
    if op == "cancel":
        fields(e, "op job")
        require(job["status"] in ("leased", "waiting"))
        job["status"] = "cancelled"
    elif op == "assign":
        fields(e, "op job worker expires")
        worker = stamp(s, token(e["worker"]))
        require(worker[1] == "worker")
        require(
            job["status"] == "waiting"
            or (job["status"] == "leased" and job["expires"] <= now)
        )
        job.update(
            status="leased",
            worker=worker,
            seq=job["seq"] + 1,
            expires=integer(e["expires"], now + 1, now + 600),
        )
    else:
        fields(e, "op job seq sha " + ("expires" if op == "heartbeat" else "body"))
        require(
            stamp(s, user) == job.get("worker")
            and integer(e["seq"], 1) == job["seq"]
            and sha(e["sha"]) == job["sha"]
        )
        if op == "result":
            raw = decode(e["body"])
            if job["status"] == "received":
                require(code(raw) == job["result"])
                return {"state": "received", "sha": job["result"], "duplicate": True}
        require(job["status"] == "leased" and now < job["expires"])
        if op == "heartbeat":
            job["expires"] = integer(e["expires"], job["expires"] + 1, now + 600)
        else:
            job.update(status="received", result=store(db, key, raw))
            return {"state": "received", "sha": job["result"], "duplicate": False}
    return {"state": job["status"], "seq": job["seq"]}


def accept(s, session, e, now):
    # The session actor is an externally authenticated local principal, not a form field.
    fields(e, "op")
    name = session.actor
    invite = s["invites"].get(name)
    require(
        name not in s["members"]
        and invite
        and covers(s, invite)
        and now < invite["expires"]
        and session.epoch == 1
    )
    s["members"][name] = {"role": invite["role"], "epoch": 1, "active": True}
    s["invites"].pop(name)
    return {"state": "enrolled"}


def execute(db, session, event, now):
    """One action, serialized policy and object checks. Raises Denied after logging refusal.

    A trusted host must supply session, clock and connection. No transfer to an
    untrusted client may use the rehearsal endpoint as an identity source.
    """
    key = token(session.tenant), token(session.project)
    actor = token(session.actor)
    integer(session.epoch, 1)
    integer(now, 1)
    op = enum(event["op"], set.union(*ROLES.values()) | {"accept"})
    need(not db.in_transaction, "请在独立事务执行")
    rejected = False
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT organizational,state FROM custody_project WHERE tenant=? AND project=?",
            key,
        ).fetchone()
        require(row)
        org, s = bool(row[0]), json.loads(row[1])
        db.execute("SAVEPOINT operation")
        try:
            require(now >= s["clock"])
            s["clock"] = now
            if op == "accept":
                require(not org and session.authorization is None)
                result = accept(s, session, event, now)
            else:
                role = verify(session, org, s)
                require(op in ROLES[role] and not (org and op == "invite"))
                result = transition(db, key, s, actor, role, event, now)
                verify(session, org, s)
            db.execute(
                "UPDATE custody_project SET state=? WHERE tenant=? AND project=?",
                (json.dumps(s, ensure_ascii=False), *key),
            )
        except Denied:
            db.execute("ROLLBACK TO operation")
            rejected = True
        db.execute("RELEASE operation")
        committed = json.loads(row[1]) if rejected else s
        db.execute(
            "INSERT INTO custody_audit(tenant,project,actor,operation,stamp,allowed,request_sha,projection_sha) VALUES(?,?,?,?,?,?,?,?)",
            (*key, actor, op, now, int(not rejected), digest(event), digest(committed)),
        )
    if rejected:
        raise Denied("本次操作被拒绝，原件未修改")
    return result
