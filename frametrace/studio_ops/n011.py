from ..production import *
from ..egress8 import schema, permission

SPEC = spec(
    "线下副本回执",
    "根据已放行编号登记接收方和人工通知凭据。已下载文件无法远程删除。",
    num("event", "放行编号", 1, 1),
    text("recipient", "接收方代号"),
    option("action", "记录", "登记副本", "通知停用", "收到回执", "查看"),
    text("proof", "回执或通知单号"),
)


def run(c, d):
    key = (c.pid, d["event"], expect(d["recipient"], 50))
    with c.store.tx() as db:
        schema(db)
        db.execute(
            "create table if not exists receipt8(pid text,event integer,who text,action text,evidence text,stamp text default current_timestamp,unique(pid,event,who,action))"
        )
        obj = db.execute(
            "select hashes from outbound8 where pid=? and id=? and status='已放行'",
            key[:2],
        ).fetchone()
        need(obj, "找不到此放行记录")
        past = db.execute(
            "select count(*) from receipt8 where pid=? and event=? and who=?", key
        ).fetchone()[0]
        if d["action"] != "查看":
            need(
                past < 3 and d["action"] == ["登记副本", "通知停用", "收到回执"][past],
                "请按顺序登记，同状态不可重复",
            )
            db.execute(
                "insert into receipt8(pid,event,who,action,evidence) values(?,?,?,?,?)",
                (*key, d["action"], expect(d["proof"], 100)),
            )
        rows = [
            dict(x)
            for x in db.execute(
                "select event as 编号,who as 接收方,action as 动作,evidence as 凭据,stamp as UTC from receipt8 where pid=? and event=? and who=? order by rowid",
                key,
            )
        ]
        restricted = any(
            permission(db, h) in ("已撤回", "已过期") for h in json.loads(obj[0])
        )
    dump(c, "receipt.json", rows)
    return result(
        f"副本记录 {len(rows)} 条" + (" · 许可受限" if restricted else ""),
        rows,
        ["通知须在线下实际送达，回执不证明删除"],
    )
