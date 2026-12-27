from ..production import *

SPEC = spec(
    "素材期限与撤回",
    "用原件摘要关联本机项目。登记仅记录已有许可，不能替代合同。",
    text("hash", "原件 SHA-256", "", from_op="v101", from_key="data.sha256"),
    option("action", "用途", "仅内部", "允许展示", "撤回"),
    text("until", "有效至 YYYY-MM-DD"),
    text("proof", "授权凭据或撤回依据"),
)


def prepare(db):
    db.execute(
        "create table if not exists rights_log(id integer primary key,sha text,scope text,until text,proof text,pid text,stamp text default current_timestamp)"
    )


def permission(db, h):
    prepare(db)
    r = db.execute(
        "select * from rights_log where sha=? order by id desc limit 1", (h,)
    ).fetchone()
    if not r:
        return "未登记"
    if r["scope"] == "撤回":
        return "已撤回"
    return r["scope"] if r["until"] >= date.today().isoformat() else "已过期"


def run(ctx, d):
    h = d["hash"].strip().lower()
    need(re.fullmatch("[0-9a-f]{64}", h), "请填写 64 位原件摘要")
    scope = d["action"]
    proof = expect(d["proof"])
    until = date.fromisoformat(d["until"]).isoformat() if scope != "撤回" else ""
    if until:
        need(until >= date.today().isoformat(), "授权日期已失效")
    with ctx.store.tx() as db:
        before = permission(db, h)
        db.execute(
            "insert into rights_log(sha,scope,until,proof,pid) values(?,?,?,?,?)",
            (h, scope, until, proof, ctx.pid),
        )
        after = permission(db, h)
    return result(
        "本机许可已更新",
        [{"此前": before, "现在": after, "期限": until, "原件": h}],
        hash=h,
        state=after,
    )
