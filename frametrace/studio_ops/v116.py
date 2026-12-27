from ..production import *
from ..handoff import Dossier
from .v103 import audit

SPEC = spec(
    "交付双人复核",
    "先到复核交接完成本地自检。复核人和制作者须分开登记，本机未接身份认证。",
    text("author", "制作者"),
    text("reviewer", "复核人，须与自检一致"),
    text("audience", "接收范围，须与自检一致"),
    area("extra", "附加原件摘要，每行一个"),
    toggle("confirmed", "已确认全部授权和内容范围，允许交接主件"),
)


def table(db):
    db.execute(
        "create table if not exists studio_clearance(pid text,v integer,token text primary key,body text,revoked text)"
    )


def parties(a, b):
    a, b = expect(a, 48), expect(b, 48)
    need(a.casefold() != b.casefold(), "制作者不可自审")
    return a, b


def policy(c, db, a, b, aud, extra):
    table(db)
    record = Dossier(c.store, db, c.pid, c.v)
    need(not record.block and record.review, "请先处理阻断项并完成本版有效自检")
    r = record.review
    need(r["audience"] == aud and r["reviewer"] == b, "复核人或接收方与本版确认不匹配")
    rows, keys = audit(c, db, extra)
    need(all(x["状态"] == "允许展示" for x in rows), "部分来源未获展示许可")
    marks = {}
    for key in keys:
        marks[key] = db.execute(
            "select max(id) from rights_log where sha=?", (key,)
        ).fetchone()[0]
    return dict(
        pid=c.pid,
        v=c.v,
        author=a,
        reviewer=b,
        audience=aud,
        review_id=r["id"],
        until=r["until"],
        artifact=record.artifact,
        marks=marks,
        extra=extra,
        format="movie.mp4" if record.movie else "model.step",
    )


def run(ctx, d):
    from uuid import uuid4

    a, b = parties(d["author"], d["reviewer"])
    need(d["confirmed"], "请逐项确认来源许可")
    extra = [i.strip() for i in d["extra"].splitlines() if i.strip()]
    with ctx.store.tx() as db:
        data = policy(ctx, db, a, b, expect(d["audience"]), extra)
        token = uuid4().hex
        db.execute(
            "update studio_clearance set revoked='已被新版复核替代' where pid=? and v=? and revoked is null",
            (ctx.pid, ctx.v),
        )
        db.execute(
            "insert into studio_clearance values(?,?,?,?,null)",
            (ctx.pid, ctx.v, token, compact(data)),
        )
    return result(
        "交接候选已登记，仅本机有效",
        [{"接收方": data["audience"], "有效至": data["until"], "交接单号": token}],
        token=token,
        audience=data["audience"],
    )
