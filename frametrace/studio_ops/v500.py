"""Project-scoped local roles. No identity provider or remote permissions."""

from contextlib import contextmanager
from datetime import datetime, timezone
import time, re
from ..production import need, result, spec, text, option, num, expect

ACCESS = {
    "制作者": ["制作"],
    "复核人": ["复核"],
    "项目负责人": ["制作", "复核", "交付"],
}
SPEC = spec(
    "项目分工表",
    "分工仅约束本机工单认领。成员代号由操作者填写，不能代替登录与身份认证。",
    option("action", "操作", "登记", "撤销", "查看"),
    text("name", "成员代号", "制作A"),
    option("role", "项目角色", *ACCESS),
    num("days", "授权天数", 7, 1, 365, step=1),
)


def code(s):
    s = expect(s, 48)
    need(
        re.fullmatch(r"[\w][\w.-]*", s),
        "请使用字母、数字、汉字、短横线、下划线或点号组成代号",
    )
    return s


def positive(x, maxval=10**9, lo=1):
    need(type(x) is int and lo <= x <= maxval, f"请填写 {lo} 至 {maxval} 之间的整数")
    return x


def now():
    return int(time.time())


def stamp(ts):
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


@contextmanager
def transaction(ctx):
    with ctx.store.tx() as db:
        latest = db.execute(
            "select max(v) from revision where pid=?", (ctx.pid,)
        ).fetchone()[0]
        need(latest == ctx.v, "当前项目已更新，请切换到最新修订")
        db.execute(
            """create table if not exists ops_role(seq integer primary key, pid text not null, rev integer not null, name text not null, role text not null, until integer not null, action text not null, ts integer not null)"""
        )
        db.execute("create index if not exists ops_role_name on ops_role(pid,name,seq)")
        yield db


def role(db, pid, name):
    return db.execute(
        "select * from ops_role where pid=? and name=? order by seq desc limit 1",
        (pid, name),
    ).fetchone()


def can(entry, task, ts):
    return bool(
        entry
        and entry["action"] == "登记"
        and entry["until"] > ts
        and task in ACCESS[entry["role"]]
    )


def run(ctx, d):
    action = d["action"]
    need(action in ("登记", "撤销", "查看"), "未知分工动作")
    with transaction(ctx) as db:
        ts = now()
        if action != "查看":
            name = code(d["name"])
            prev = role(db, ctx.pid, name)
            if action == "撤销":
                need(prev and prev["action"] == "登记", "未找到可撤销的分工")
                duty = prev["role"]
                until = ts
            else:
                duty = d["role"]
                need(duty in ACCESS, "角色无效")
                until = ts + 86400 * positive(d["days"], 365)
            db.execute(
                "insert into ops_role(pid,rev,name,role,until,action,ts) values(?,?,?,?,?,?,?)",
                (ctx.pid, ctx.v, name, duty, until, action, ts),
            )
        members = db.execute(
            "select * from ops_role where seq in (select max(seq) from ops_role where pid=? group by name) order by name",
            (ctx.pid,),
        ).fetchall()
    rows = []
    for r in members:
        state = (
            "已撤销"
            if r["action"] == "撤销"
            else "有效"
            if r["until"] > ts
            else "已过期"
        )
        rows.append(
            {
                "成员": r["name"],
                "角色": r["role"],
                "状态": state,
                "可认领": "、".join(ACCESS[r["role"]]) if state == "有效" else "—",
                "截至 UTC": stamp(r["until"]),
            }
        )
    return result(
        f"本项目 {len(rows)} 位成员 · 当前有效 {sum(r['状态'] == '有效' for r in rows)} 位",
        rows,
        member=d["name"],
    )
