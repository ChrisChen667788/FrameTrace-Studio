from ..production import *
from ..layers8 import index

SPEC = spec(
    "独立资产卡",
    "登记图号、原件和使用场景。审签结论仅登记线下凭证，不产生制造放行。",
    text("number", "图号与版次"),
    text("origin", "来源标识"),
    text("use", "用途", "外观预览"),
    option("state", "状态", "待核对", "已复核", "退回"),
    text("review", "审签单号"),
    kind="cad",
)


def run(c, d):
    if d["state"] != "待核对":
        expect(d["review"])
    with c.store.tx() as db:
        g = index(db, c.pid, c.v, c.project)
        a = g["nodes"]["asset/part"]
        doc = dict(
            figure=expect(d["number"]),
            source=expect(d["origin"]),
            use=expect(d["use"]),
            unit=c.project.params["unit"],
            asset=a["signature"],
            state=d["state"],
            proof=d["review"],
            revision=c.v,
        )
        db.execute(
            "create table if not exists ft8_cards(id integer primary key,pid text,v integer,hash text,doc text,unique(pid,v,hash))"
        )
        db.execute(
            "insert or ignore into ft8_cards(pid,v,hash,doc) values(?,?,?,?)",
            (c.pid, c.v, fingerprint(doc), compact(doc)),
        )
    dump(c, "asset.json", doc)
    return result(doc["figure"] + " · " + d["state"], [doc], hash=fingerprint(doc))
