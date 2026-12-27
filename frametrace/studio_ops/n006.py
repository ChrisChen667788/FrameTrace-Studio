from ..production import *
from ..desk import current

SPEC = spec(
    "保存工作位置",
    "按当前修订保存一个恢复点。可在同一版本找回选择、帧和待改字段。",
    text("name", "恢复点名称", "剪辑台"),
    option("action", "动作", "保存", "取回", "移除"),
    grid(
        "state",
        "对象、帧和草稿",
        dict(selection="", frame=0, zoom=1, focus="", caret=0, draft={}),
    ),
)


def run(c, d):
    name = expect(d["name"], 40)
    key = (c.pid, c.v, name)
    with c.store.tx() as db:
        current(db, c.pid, c.v)
        db.execute(
            "create table if not exists position8(pid text,v integer,name text,payload text,primary key(pid,v,name))"
        )
        if d["action"] == "保存":
            x = d["state"]
            for k in ["caret", "frame"]:
                need(type(x[k]) is int and 0 <= x[k] < 10000000, "位置无效")
            need(
                0.01 <= x["zoom"] <= 100
                and isinstance(x["draft"], dict)
                and isinstance(x["focus"], str),
                "缩放或字段有误",
            )
            if x["selection"]:
                need(
                    x["selection"] in [s.id for s in c.project.shots]
                    or x["selection"] in (c.project.params or {}),
                    "目标不存在",
                )
            db.execute(
                "insert or replace into position8 values(?,?,?,?)", (*key, compact(x))
            )
        else:
            r = db.execute(
                "select payload from position8 where pid=? and v=? and name=?", key
            ).fetchone()
            need(r, "本次修订没有这个恢复点")
            x = json.loads(r[0])
            if d["action"] == "移除":
                db.execute("delete from position8 where pid=? and v=? and name=?", key)
                return result("恢复点已移除，历史记录保留")
    dump(c, "position.json", x)
    return result(
        name + " · " + str(x["frame"]) + " 帧",
        [dict(焦点=x["focus"], 位置=x["caret"], 缩放=x["zoom"])],
        state=x,
    )
