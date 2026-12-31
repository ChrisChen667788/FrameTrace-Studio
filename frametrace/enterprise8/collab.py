"""Server-side collaboration using short-lived project capabilities, never client roles."""

from contextlib import contextmanager
from types import SimpleNamespace
from pathlib import Path
from tempfile import TemporaryDirectory
import time, json, hashlib, base64, secrets
from ..production import compact, need, expect, fingerprint
from ..projects import Project
from ..studio_ops import v504
from ..studio_ops.v500 import code, positive
from ..egress8 import inspect as rights, keys
from . import team, split
from .identity import Principal


def sha(buf):
    return hashlib.sha256(buf).hexdigest()


def now():
    return int(time.time())


def install(db):
    team.schema(db)
    for sql in (
        """create table if not exists fleet86_segments (
        tenant text,pid text,v int,job text,batch text,sid text,frames int,primary key(tenant,pid,v,job))""",
        """create table if not exists fleet86_receipts (
        tenant text,pid text,v int,job text,version int,source text,sha text,holder text,
        leasehash text,certificate text,loopback int,stamp int,primary key(tenant,pid,v,job,version))""",
        """create table if not exists team86_jobs (
    tenant text,pid text,v int,job text,actor text,actor_key text,source text,state text,version int,
    until int default 0, holder text,lease text,sha text,size int,kind text,primary key(tenant,pid,v,job))""",
        """create table if not exists team86_objects (
    tenant text,pid text,v int,sha text,body blob,primary key(tenant,pid,v,sha))""",
        """create table if not exists team86_notes (
    seq integer primary key,tenant text,pid text,v int,actor text,frame int,text text,job text,version int,stamp int)""",
        """create table if not exists team86_reviews (
    tenant text,pid text,v int,job text,sha text,scope text,who text,who_key text,reference text,
    primary key(tenant,pid,v,job,scope))""",
        """create table if not exists team86_invite (
    tenant text,pid text,v int,sponsor text,name text,role text,until int,token text primary key)""",
        """create table if not exists team86_docs (
    tenant text,pid text,v int,version int,actor text,body text,primary key(tenant,pid,v,version))""",
        """create table if not exists team86_branch (
    id integer primary key,tenant text,pid text,v int,base int,actor text,body text,resolved int default 0)""",
        """create table if not exists team86_grants (
    tenant text,pid text,v int,job text,sha text,recipient text,until int,issuer text,
    primary key(tenant,pid,v,job,recipient))""",
        """create table if not exists team86_request (
    tenant text,pid text,v int,identity text,reference text,digest text,answer text,primary key(tenant,pid,v,identity,reference))""",
    ):
        db.execute(sql)


def decode(x):
    try:
        b = base64.b64decode(x, validate=True)
    except Exception as e:
        raise ValueError("团队凭证无效") from e
    need(len(b) == 48, "团队凭证无效")
    return b


def scope(tenant, pid, v):
    return (code(tenant), code(pid), positive(v))


def check_project(db, key):
    _, pid, v = key
    row = db.execute(
        "select v,body from revision where pid=? order by v desc limit 1", (pid,)
    ).fetchone()
    need(row and row["v"] == v, "项目修订已变化或不存在")
    return Project.model_validate_json(row["body"])


def member(db, key, identity):
    tenant, pid, _ = key
    row = db.execute(
        "select * from ft8_member where tenant=? and pid=? and keyhash=? and until>?",
        (tenant, pid, identity, now()),
    ).fetchone()
    need(row, "成员授权失效")
    return row


@contextmanager
def guard(store, key, card, *roles):
    # No network operations under SQLite's writer lock. Commit opens two guards.
    grant = card.authorize(key) if isinstance(card, Principal) else None
    with store.tx() as db:
        install(db)
        who = member(db, key, grant.sync(db) if grant else team.key(card))
        need(not roles or who["role"] in roles, "无对应角色权限")
        project = check_project(db, key)
        if grant:
            who = dict(who, review_scope=grant.rule.review_scope)
        yield db, who, project
        member(db, key, who["keyhash"])
        if grant:
            grant.check()


def event(db, key, who, action, **data):
    team.audit(db, SimpleNamespace(pid=key[1], v=key[2]), who, "collab." + action, data)


def accept(store, key, raw):
    with store.tx() as db:
        install(db)
        r = db.execute(
            "select * from team86_invite where token=? and tenant=? and pid=? and v=? and until>?",
            (team.key(raw), *key, now()),
        ).fetchone()
        need(r, "邀请已失效")
        check_project(db, key)
        sponsor = member(db, key, r["sponsor"])
        need(
            sponsor["role"] == "owner" and sponsor["until"] >= now() + 61,
            "邀请授权已撤销",
        )
        need(
            not db.execute(
                "select 1 from ft8_member where pid=? and tenant=? and name=?",
                (key[1], key[0], r["name"]),
            ).fetchone(),
            "成员已存在",
        )
        db.execute("delete from team86_invite where token=?", (r["token"],))
        token = team.provision(
            db,
            key[1],
            key[0],
            r["name"],
            r["role"],
            max(60, min(3600, sponsor["until"] - now())),
        )
        event(db, key, sponsor, "accept", name=r["name"], role=r["role"])
        return token


def doc(db, key, version=None):
    row = db.execute(
        "select version,body from team86_docs where tenant=? and pid=? and v=? and (? is null or version=?) order by version desc limit 1",
        (*key, version, version),
    ).fetchone()
    need(row or version in (None, 0), "找不到比较基线")
    return (row[0], json.loads(row[1])) if row else (0, {})


def state(store, key, card, cursor=0):
    with guard(store, key, card, "owner", "maker", "review") as (db, w, p):

        def rows(sql, *extra):
            return [dict(r) for r in db.execute(sql, (*key, *extra))]

        jobs = rows(
            "select job,state,version,actor,sha,size,kind,until,source from team86_jobs where tenant=? and pid=? and v=? order by rowid desc limit 200"
        )
        notes = rows(
            "select seq,actor,frame,text,job,version,stamp from team86_notes where tenant=? and pid=? and v=? order by seq desc limit 200"
        )
        reviews = rows(
            "select job,scope,who,reference,sha from team86_reviews where tenant=? and pid=? and v=?"
        )
        branches = rows(
            "select id,base,actor,body from team86_branch where tenant=? and pid=? and v=? and resolved=0"
        )
        events = [
            dict(r)
            for r in db.execute(
                "select seq,actor,action,at,digest from ft8_log where tenant=? and pid=? and rev=? and seq>? order by seq limit 100",
                (*key, cursor),
            )
        ]
        n, body = doc(db, key)
        for b in branches:
            b["changes"] = json.loads(b.pop("body"))
            _, base = doc(db, key, b["base"])
            b["compare"] = {
                k: dict(base=base.get(k), current=body.get(k), incoming=v)
                for k, v in b["changes"].items()
            }
        return dict(
            tenant=key[0],
            rev=key[2],
            member=w["name"],
            role=w["role"],
            shot_count=len(p.shots),
            project_sha=fingerprint(p.model_dump()),
            jobs=jobs,
            segments=rows("""select s.batch,s.job,s.sid,s.frames,j.sha,j.state,j.source,r.certificate
                from fleet86_segments s join team86_jobs j using (tenant,pid,v,job)
                left join fleet86_receipts r using (tenant,pid,v,job)
                where s.tenant=? and s.pid=? and s.v=? order by s.batch,s.sid"""),
            notes=notes,
            reviews=reviews,
            branches=branches,
            document=body,
            version=n,
            events=events,
            cursor=events[-1]["seq"] if events else cursor,
        )


def job(db, key, j):
    x = db.execute(
        "select * from team86_jobs where tenant=? and pid=? and v=? and job=?",
        (*key, code(j)),
    ).fetchone()
    need(x, "工单不存在")
    return x


def guard_sources(db, p, extra=()):
    need(not rights(db, keys(p) | set(extra), []), "材料或成果授权已失效")


def valid_actor(db, key, row):
    actor = member(db, key, row["actor_key"])
    need(actor["role"] == "maker" and actor["name"] == row["actor"], "提交人授权已失效")


def verify_lease(db, key, w, p, j, lease, version):
    r = job(db, key, j)
    valid_actor(db, key, r)
    guard_sources(db, p)
    need(
        r["state"] == "running"
        and r["holder"] == w["keyhash"]
        and r["version"] == version
        and r["until"] > now()
        and secrets.compare_digest(r["lease"], sha(lease.encode()))
        and fingerprint(p.model_dump()) == r["source"],
        "租约、版本或来源已失效",
    )
    return r


def previous_commit(db, key, w, p, j, lease, version, h, size):
    record = db.execute(
        "select * from fleet86_receipts where tenant=? and pid=? and v=? and job=? and version=?",
        (*key, code(j), version),
    ).fetchone()
    if record:
        r = job(db, key, j)
        valid_actor(db, key, r)
        guard_sources(db, p, [h])
        need(
            record["holder"] == w["keyhash"]
            and record["sha"] == h
            and secrets.compare_digest(record["leasehash"], sha(lease.encode()))
            and record["source"] == fingerprint(p.model_dump())
            and r["sha"] == h
            and r["state"] in ("review", "signed"),
            "回片重试与原租约或成果不符",
        )
        return dict(
            sha=h,
            size=size,
            job=code(j),
            version=r["version"],
            state=r["state"],
            replayed=True,
        )


def commit(store, key, card, j, lease, version, data, seconds=None):
    need(type(data) == bytes and 0 < len(data) <= 24 * 1024**2, "文件大小不符")
    h = sha(data)
    with guard(store, key, card, "maker", "worker") as (db, w, p):
        if isinstance(card, Principal):
            need(w["role"] == "worker", "仅专用节点可回片")
            replay = previous_commit(db, key, w, p, j, lease, version, h, len(data))
            if replay:
                return replay
        verify_lease(db, key, w, p, j, lease, version)
        segment = db.execute(
            "select sid,frames from fleet86_segments where tenant=? and pid=? and v=? and job=?",
            (*key, code(j)),
        ).fetchone()
    # expensive validation is outside the transaction. Re-authenticate the actual write.
    with TemporaryDirectory() as t:
        out = Path(t)
        if p.kind == "cad":
            from ..cad import inspect_step

            need(data.startswith(b"ISO-10303-21;"), "未返回 STEP")
            target = out / "part.step"
            target.write_bytes(data)
            inspect_step(p.params, target)
        else:
            v504.run(
                SimpleNamespace(out=out),
                dict(
                    order=j,
                    sha=h,
                    movie=data,
                    seconds=segment["frames"] / 24 if segment else seconds,
                    minimum=1280,
                    tolerance=0.1,
                    audio=bool(p.voice),
                ),
            )
            if segment:
                split.verify(out / "delivery.mp4", segment["frames"])
    with guard(store, key, card, "maker", "worker") as (db, w, p):
        if isinstance(card, Principal):
            need(w["role"] == "worker", "仅专用节点可回片")
            replay = previous_commit(db, key, w, p, j, lease, version, h, len(data))
            if replay:
                return replay
        r = verify_lease(db, key, w, p, j, lease, version)
        guard_sources(db, p, [h])
        db.execute(
            "insert or ignore into team86_objects values(?,?,?,?,?)", (*key, h, data)
        )
        db.execute(
            "update team86_jobs set state='review',sha=?,size=?,until=0,holder=null,lease=null,version=version+1 where tenant=? and pid=? and v=? and job=?",
            (h, len(data), *key, j),
        )
        extra = {}
        if isinstance(card, Principal):
            db.execute(
                "insert into fleet86_receipts values(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    *key,
                    code(j),
                    version,
                    r["source"],
                    h,
                    w["keyhash"],
                    sha(lease.encode()),
                    card.cert,
                    int(card.loopback),
                    now(),
                ),
            )
            extra.update(certificate=card.cert, loopback=card.loopback, version=version)
        event(
            db,
            key,
            w,
            "commit",
            job=j,
            source=r["source"],
            sha=h,
            submitter=r["actor"],
            **extra,
        )
        return dict(sha=h, size=len(data), job=j, version=version + 1, state="review")


def approvals(db, key, r):
    approvals = {}
    for a in db.execute(
        "select * from team86_reviews where tenant=? and pid=? and v=? and job=? and sha=?",
        (*key, r["job"], r["sha"]),
    ):
        w = member(db, key, a["who_key"])
        need(
            w["name"] == a["who"]
            and w["name"] != r["actor"]
            and w["role"] == ("owner" if a["scope"] == "manufacturing" else "review"),
            "签核职责已失效",
        )
        approvals[a["scope"]] = w["name"]
    return approvals


def media(store, key, card, j, offline=False):
    with guard(store, key, card, "owner", "maker", "review") as (db, w, p):
        r = job(db, key, j)
        valid_actor(db, key, r)
        need(
            r["state"] in ("review", "signed")
            and (w["role"] != "maker" or w["keyhash"] == r["actor_key"]),
            "无此成果权限",
        )
        guard_sources(db, p, [r["sha"]])
        if isinstance(card, Principal) and r["state"] == "signed":
            need(
                set(approvals(db, key, r)) >= {"engineering", "appearance"},
                "复审职责已失效",
            )
        grant = None
        if offline:
            grant = db.execute(
                "select * from team86_grants where tenant=? and pid=? and v=? and job=? and sha=? and recipient=? and until>?",
                (*key, j, r["sha"], w["keyhash"], now()),
            ).fetchone()
            need(
                grant and member(db, key, grant["issuer"])["role"] == "owner",
                "无有效离线授权",
            )
            need(
                set(approvals(db, key, r)) >= {"engineering", "appearance"},
                "离线复核已失效",
            )
        row = db.execute(
            "select body from team86_objects where tenant=? and pid=? and v=? and sha=?",
            (*key, r["sha"]),
        ).fetchone()
        need(row and sha(row[0]) == r["sha"], "回片内容变更")
        event(db, key, w, "offline" if offline else "download", job=j, sha=r["sha"])
        return row[0], dict(
            tenant=key[0],
            pid=key[1],
            rev=key[2],
            job=j,
            member=w["name"],
            kind=r["kind"],
            sha=r["sha"],
            expires=min(grant["until"], w["until"]) if grant else None,
            mode="readonly",
            manufacturing=False,
        )


def edit(db, key, w, d, merge):
    n, body = doc(db, key)
    base = positive(d["base"], 10**9, 0)
    if merge:
        b = db.execute(
            "select * from team86_branch where tenant=? and pid=? and v=? and id=? and resolved=0",
            (*key, positive(d["branch"])),
        ).fetchone()
        need(b and n == base, "分支失效或合并基线变化")
        changes = json.loads(b["body"])
        _, before = doc(db, key, b["base"])
        conflicts = {
            k
            for k, v in changes.items()
            if before.get(k) != body.get(k) and body.get(k) != v
        }
        resolution = d.get("resolve", {})
        need(
            type(resolution) == dict and set(resolution) == conflicts,
            "请逐项选择冲突解决方式",
        )
        for field, choice in resolution.items():
            need(choice in ("ours", "theirs"), "请选择 ours 或 theirs")
            if choice == "ours":
                del changes[field]
        db.execute("update team86_branch set resolved=? where id=?", (n + 1, b["id"]))
    else:
        _, before = doc(db, key, base)
        changes = d["changes"]
        need(type(changes) == dict and 0 < len(changes) <= 20, "请指定变更字段")
        changes = {code(k): expect(v, 600) for k, v in changes.items()}
        if base != n:
            branch = db.execute(
                "insert into team86_branch(tenant,pid,v,base,actor,body) values(?,?,?,?,?,?)",
                (*key, base, w["name"], compact(changes)),
            ).lastrowid
            event(db, key, w, "conflict", branch=branch, base=base, head=n)
            return dict(conflict=True, branch=branch, version=n)
    body.update(changes)
    need(len(body) <= 200, "协作字段超限")
    db.execute(
        "insert into team86_docs values(?,?,?,?,?,?)",
        (*key, n + 1, w["name"], compact(body)),
    )
    event(
        db,
        key,
        w,
        "merge" if merge else "edit",
        version=n + 1,
        fields=sorted(changes),
        digest=fingerprint(body),
    )
    return dict(version=n + 1, conflict=False)


def member_name(db, key, name):
    row = db.execute(
        "select * from ft8_member where tenant=? and pid=? and name=? and until>?",
        (*key[:2], code(name), now()),
    ).fetchone()
    need(row, "成员不存在或已失效")
    return row


PERMISSIONS = {
    "worker": {"claim", "renew", "fail"},
    "owner": {
        "invite",
        "revoke",
        "merge",
        "edit",
        "cancel",
        "grant",
        "attest",
        "note",
        "return",
    },
    "maker": {"queue", "claim", "renew", "fail", "cancel", "edit", "note"},
    "review": {"attest", "note", "return"},
}


def command(store, key, card, d):
    action = code(d["action"])
    with guard(store, key, card) as (db, w, p):
        if action == "split":
            need(
                isinstance(card, Principal) and w["role"] == "maker", "需要组织制作成员"
            )
            return split.enqueue(db, key, w, p, d["batch"])
        need(action in PERMISSIONS[w["role"]], "无此操作权限")
        if isinstance(card, Principal):
            need(
                action not in ("invite", "revoke", "grant")
                and (action not in PERMISSIONS["worker"] or w["role"] == "worker"),
                "组织成员、节点和离线权限由专用策略管理",
            )
            if action == "attest":
                need(d["scope"] != "manufacturing", "节点服务不签发制造许可")
                need(
                    w["role"] == "review" and d["scope"] == w["review_scope"],
                    "复审职责不符",
                )
        if action in ("edit", "merge"):
            return edit(db, key, w, d, action == "merge")
        if action == "invite":
            name, role = code(d["name"]), d["role"]
            need(role in ("maker", "review"), "仅可邀请制作或复审")
            raw = secrets.token_bytes(48)
            until = min(w["until"], now() + 600)
            db.execute(
                "insert into team86_invite values(?,?,?,?,?,?,?,?)",
                (*key, w["keyhash"], name, role, until, team.key(raw)),
            )
            event(db, key, w, "invite", name=name, role=role)
            return dict(invitation=base64.b64encode(raw).decode(), expires=until)
        if action == "revoke":
            target = member_name(db, key, d["name"])
            need(target["role"] != "owner", "禁止线上变更签发人")
            team.provision(db, key[1], key[0], target["name"], "revoke")
            db.execute(
                "update team86_jobs set state='cancelled',until=0,version=version+1,lease=null where tenant=? and pid=? and actor_key=? and state in ('queued','running')",
                (*key[:2], target["keyhash"]),
            )
            db.execute(
                "update team86_jobs set until=0 where tenant=? and pid=? and holder=?",
                (*key[:2], target["keyhash"]),
            )
            event(db, key, w, "revoke", name=target["name"])
            return dict(revoked=True)
        if action in ("queue", "note"):
            req = d.get("request")
            if req:
                rk = (*key, w["keyhash"], code(req))
                prior = db.execute(
                    "select * from team86_request where tenant=? and pid=? and v=? and identity=? and reference=?",
                    rk,
                ).fetchone()
                if prior:
                    need(fingerprint(d) == prior["digest"], "请求号冲突")
                    return json.loads(prior["answer"])
            if action == "queue":
                j = code(d["job"])
                guard_sources(db, p)
                need(
                    not p.reference and not any(s.asset for s in p.shots),
                    "工作节点暂不分发外部素材",
                )
                need(
                    not db.execute(
                        "select 1 from team86_jobs where tenant=? and pid=? and v=? and job=?",
                        (*key, j),
                    ).fetchone(),
                    "工单号冲突",
                )
                db.execute(
                    "insert into team86_jobs(tenant,pid,v,job,actor,actor_key,source,state,version,kind) values(?,?,?,?,?,?,?,'queued',1,?)",
                    (
                        *key,
                        j,
                        w["name"],
                        w["keyhash"],
                        fingerprint(p.model_dump()),
                        p.kind,
                    ),
                )
                answer = dict(job=j, state="queued", version=1)
            else:
                j = code(d["job"]) if d.get("job") else None
                frame = positive(d["frame"], 10**6, 0)
                version = job(db, key, j)["version"] if j else doc(db, key)[0]
                seq = db.execute(
                    "insert into team86_notes(tenant,pid,v,actor,frame,text,job,version,stamp) values(?,?,?,?,?,?,?,?,?)",
                    (
                        *key,
                        w["name"],
                        frame,
                        expect(d["text"], 1000),
                        j,
                        version,
                        now(),
                    ),
                ).lastrowid
                answer = dict(seq=seq, job=j, frame=frame, version=version)
            if req:
                db.execute(
                    "insert into team86_request values(?,?,?,?,?,?,?)",
                    (*rk, fingerprint(d), compact(answer)),
                )
            event(db, key, w, action, **answer)
            return answer
        if action == "claim":
            guard_sources(db, p)
            wanted = code(d["job"]) if d.get("job") else None
            row = db.execute(
                """select j.* from team86_jobs j join ft8_member m on m.keyhash=j.actor_key
                where j.tenant=? and j.pid=? and j.v=? and m.until>? and (j.state='queued' or (j.state='running' and j.until<=?))
                and (? is null or j.job=?) order by j.rowid limit 1""",
                (*key, now(), now(), wanted, wanted),
            ).fetchone()
            if not row:
                return dict(job=None)
            valid_actor(db, key, row)
            need(fingerprint(p.model_dump()) == row["source"], "来源修订已变")
            j = row["job"]
            lease = secrets.token_hex(32)
            until = min(w["until"], now() + 90)
            db.execute(
                "update team86_jobs set state='running',holder=?,lease=?,version=version+1,until=? where tenant=? and pid=? and v=? and job=?",
                (w["keyhash"], sha(lease.encode()), until, *key, j),
            )
            event(db, key, w, "claim", job=j, version=row["version"] + 1)
            segment = db.execute(
                "select sid from fleet86_segments where tenant=? and pid=? and v=? and job=?",
                (*key, j),
            ).fetchone()
            return dict(
                job=j,
                segment=segment["sid"] if segment else None,
                lease=lease,
                until=until,
                version=row["version"] + 1,
                snapshot=p.model_dump(),
                source=row["source"],
            )
        j = code(d["job"])
        row = job(db, key, j)
        version = positive(d["version"])
        need(version == row["version"], "工单版本冲突")
        if action in ("renew", "fail"):
            verify_lease(db, key, w, p, j, expect(d["lease"], 64), version)
            if action == "renew":
                until = min(w["until"], now() + 90)
                db.execute(
                    "update team86_jobs set until=? where tenant=? and pid=? and v=? and job=?",
                    (until, *key, j),
                )
                event(db, key, w, "renew", job=j, version=version)
                return dict(until=until, version=version)
            status = "failed"
        elif action == "cancel":
            need(
                row["state"] in ("queued", "running")
                and (w["role"] == "owner" or row["actor_key"] == w["keyhash"]),
                "不可取消",
            )
            status = "cancelled"
        else:
            valid_actor(db, key, row)
            guard_sources(db, p, [row["sha"]] if row["sha"] else [])
            need(
                row["state"] in ("review", "signed") and row["sha"] == d["sha"],
                "成果状态或指纹变化",
            )
            if action == "return":
                status = "returned"
            elif action == "attest":
                subject = d["scope"]
                need(
                    subject in ("engineering", "appearance", "manufacturing"),
                    "责任类型无效",
                )
                need(
                    w["role"] == ("owner" if subject == "manufacturing" else "review")
                    and w["name"] != row["actor"],
                    "无此签核职责",
                )
                if subject == "manufacturing":
                    need(
                        row["kind"] == "cad"
                        and set(approvals(db, key, row))
                        >= {"engineering", "appearance"},
                        "须先通过工程与外观复审",
                    )
                db.execute(
                    "insert or replace into team86_reviews values(?,?,?,?,?,?,?,?,?)",
                    (
                        *key,
                        j,
                        row["sha"],
                        subject,
                        w["name"],
                        w["keyhash"],
                        expect(d["reference"], 180),
                    ),
                )
                status = (
                    "signed"
                    if set(approvals(db, key, row)) >= {"engineering", "appearance"}
                    else "review"
                )
            elif action == "grant":
                need(
                    set(approvals(db, key, row)) >= {"engineering", "appearance"},
                    "未通过工程与外观复审",
                )
                recipient = member_name(db, key, d["recipient"])
                need(
                    recipient["role"] != "maker"
                    or recipient["keyhash"] == row["actor_key"],
                    "非该成果制作人",
                )
                until = min(
                    w["until"], recipient["until"], now() + positive(d["seconds"], 3600)
                )
                db.execute(
                    "insert or replace into team86_grants values(?,?,?,?,?,?,?,?)",
                    (*key, j, row["sha"], recipient["keyhash"], until, w["keyhash"]),
                )
                event(
                    db, key, w, action, job=j, recipient=recipient["name"], until=until
                )
                return dict(expires=until, version=version)
            else:
                raise ValueError("无效操作")
        db.execute(
            "update team86_jobs set state=?,until=0,lease=null,version=version+1 where tenant=? and pid=? and v=? and job=?",
            (status, *key, j),
        )
        event(
            db,
            key,
            w,
            action,
            job=j,
            version=version + 1,
            scope=d.get("scope") if action == "attest" else None,
        )
        return dict(job=j, state=status, version=version + 1)
