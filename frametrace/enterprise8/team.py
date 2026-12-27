"""Capability-scoped transactions. Standalone CLI provisioning is restricted to the workspace owner."""

import os, time, sqlite3, hashlib, secrets, argparse
from pathlib import Path
from contextlib import closing, contextmanager
from ..studio_ops.v500 import code, transaction
from ..production import need, upload, text, fingerprint, compact

ROLES = {"maker": "制作", "review": "复审", "owner": "签发"}


def credentials():
    return text("tenant", "团队代号", "A"), upload(
        "passcard", "成员凭证文件 · 不写入项目文件区", ".ftpass"
    )


def schema(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS fleet86_scopes(tenant text,pid text, primary key(tenant,pid))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS ft8_member(pid text,tenant text,name text,role text,until int,keyhash text unique,primary key(pid,tenant,name))"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS ft8_log(seq integer primary key, pid text,tenant text,rev int,actor text,action text,payload text,prev text,digest text,at int)"
    )
    db.execute("CREATE INDEX IF NOT EXISTS ft8_lookup on ft8_log(pid,tenant,seq)")
    db.execute(
        "CREATE TABLE IF NOT EXISTS ft8_job(pid text,tenant text,job text,rev int,holder text,holder_key text,until int,version int,state text,item text,reviewer text,primary key(pid,tenant,job))"
    )


def audit(db, ctx, who, action, payload):
    row = db.execute(
        "select digest from ft8_log where pid=? and tenant=? order by seq desc limit 1",
        (ctx.pid, who["tenant"]),
    ).fetchone()
    prev = row[0] if row else ""
    data = (
        ctx.pid,
        who["tenant"],
        ctx.v,
        who["name"],
        action,
        compact(payload),
        prev,
        int(time.time()),
    )
    db.execute(
        "insert into ft8_log(pid,tenant,rev,actor,action,payload,prev,at,digest) values(?,?,?,?,?,?,?,?,?)",
        data + (fingerprint(data),),
    )


def key(body):
    need(type(body) == bytes and len(body) == 48, "凭证无效")
    return hashlib.sha256(b"FT8-MEMBER\0" + body).hexdigest()


def provision(db, pid, tenant, name, role, ttl=3600):
    schema(db)
    tenant, name = code(tenant), code(name)
    need(
        not db.execute(
            "select 1 from fleet86_scopes where tenant=? and pid=?", (tenant, pid)
        ).fetchone(),
        "组织团队由外部身份和服务端策略管理",
    )
    need(
        db.execute("select 1 from revision where pid=?", (pid,)).fetchone(),
        "项目不存在",
    )
    need(role in ROLES or role == "revoke", "角色无效")
    need(60 <= ttl <= 86400, "凭证期限为 60–86400 秒")
    db.execute(
        "delete from ft8_member where pid=? and tenant=? and name=?",
        (pid, tenant, name),
    )
    db.execute(
        "update ft8_job set until=0 where pid=? and tenant=? and holder=?",
        (pid, tenant, name),
    )
    if role == "revoke":
        return
    body = secrets.token_bytes(48)
    db.execute(
        "insert into ft8_member values(?,?,?,?,?,?)",
        (pid, tenant, name, role, int(time.time()) + ttl, key(body)),
    )
    return body


@contextmanager
def guard(ctx, d, *roles):
    with transaction(ctx) as db:
        schema(db)
        who = db.execute(
            "select * from ft8_member where pid=? and tenant=? and keyhash=? and until>?",
            (ctx.pid, code(d["tenant"]), key(d.get("passcard")), int(time.time())),
        ).fetchone()
        need(who and (not roles or who["role"] in roles), "无此项目权限或凭证过期")
        yield db, who


def task(db, ctx, who, job):
    return db.execute(
        "select * from ft8_job where pid=? and tenant=? and job=?",
        (ctx.pid, who["tenant"], code(job)),
    ).fetchone()


def main():
    parser = argparse.ArgumentParser(
        description="为受信任的本地项目分发短期身份，凭证必须存于工作区以外。"
    )
    for k in ("home", "pid", "tenant", "member"):
        parser.add_argument(k)
    parser.add_argument("role", choices=[*ROLES, "revoke"])
    parser.add_argument("--out", type=Path)
    parser.add_argument("--seconds", type=int, default=3600)
    a = parser.parse_args()
    home = Path(a.home).resolve(strict=True)
    path = home / "workspace.sqlite"
    need(path.is_file() and not path.is_symlink(), "请选择已有工作区")
    if a.role != "revoke":
        need(
            a.out
            and a.out.suffix == ".ftpass"
            and not a.out.resolve().is_relative_to(home),
            "请指定工作区外的新 .ftpass 文件",
        )
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("begin immediate")
        body = provision(db, a.pid, a.tenant, a.member, a.role, a.seconds)
        if body:
            with os.fdopen(
                os.open(a.out, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "wb"
            ) as f:
                f.write(body)


if __name__ == "__main__":
    main()
