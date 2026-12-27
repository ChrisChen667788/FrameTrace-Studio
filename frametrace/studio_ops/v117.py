from ..production import *
from .v116 import policy, table
from ..workbench import Context
import zipfile

SPEC = spec(
    "按接收人封包",
    "复核当前修订、许可和接收人。仅输出已批准的主件和交付清单。",
    text("token", "交接单号", "", from_op="v116", from_key="data.token"),
    text("audience", "指定接收人", "", from_op="v116", from_key="data.audience"),
)


def attest(c, token, aud):
    with c.store.tx() as db:
        table(db)
        row = db.execute(
            "select body from studio_clearance where token=? and pid=? and v=? and revoked is null",
            (token, c.pid, c.v),
        ).fetchone()
        need(row, "交接单不存在、已过期或已撤回")
        info = json.loads(row[0])
        need(info["audience"] == aud, "接收方不匹配")
        now = policy(c, db, info["author"], info["reviewer"], aud, info["extra"])
        need(now == info, "审核依据发生变化，需重新审批")
        return info


def allow_download(store, row):
    data = row["result"]["data"]
    attest(Context(store, row["pid"], row["v"], None), data["token"], data["audience"])


def pack(out, path, info):
    need(
        path.name in ("movie.mp4", "model.step") and digest(path) == info["artifact"],
        "主件指纹不一致",
    )
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(path, path.name)
        z.writestr(
            "delivery.json",
            compact({k: info[k] for k in ["artifact", "format", "audience", "until"]}),
        )


def run(ctx, d):
    info = attest(ctx, expect(d["token"]), expect(d["audience"]))
    pack(ctx.out / "delivery.zip", ctx.root / info["format"], info)
    return result("主件已封包，下载时将再次核验", **d)
