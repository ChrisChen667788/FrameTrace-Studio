"""Local project scoped routing preferences. Only explicit, reversible feedback."""

import json
import re
from time import time

from ..desk import current
from ..production import compact, need
from ..store import Stale
from .catalog import registry, validate_object
from .router import BLOCK, NEG, index, norm, task_hash


def read(db, pid, v, now=None):
    current(db, pid, v)
    need(
        not db.execute(
            "select 1 from desk_archive where pid=? and archived=1", (pid,)
        ).fetchone(),
        "归档工程只读",
    )
    db.execute("""create table if not exists advisor_pref(
        pid text, n integer, body text not null,expires integer, primary key(pid,n))""")
    events = [
        dict(n=n, **json.loads(body), until=end)
        for n, body, end in db.execute(
            "select n,body,expires from advisor_pref where pid=? order by n", (pid,)
        )
    ]
    return fold(events, int(time()) if now is None else now)


def fold(events, now):
    undone = {e["ref"] for e in events if e["op"] == "undo"}
    active = [
        e
        for e in events
        if e["op"] != "undo"
        and e["n"] not in undone
        and (not e["until"] or e["until"] > now)
        and e["id"] in registry()
    ]
    disabled = set()
    aliases = {}
    prefer = {}
    avoid = {}
    for e in active:
        k = e["id"]
        op = e["op"]
        if op == "disable":
            disabled.add(k)
        if op == "enable":
            disabled.discard(k)
        if op == "alias":
            aliases[e["word"]] = k
        if op == "prefer":
            prefer[e["key"]] = k
            avoid.setdefault(e["key"], set()).discard(k)
        if op == "avoid":
            avoid.setdefault(e["key"], set()).add(k)
    return {
        "disabled": sorted(disabled),
        "aliases": aliases,
        "prefer": prefer,
        "avoid": {t: sorted(v) for t, v in avoid.items()},
        "active": active,
        "epoch": len(events),
    }


def edit(db, pid, v, req, now=None):
    now = int(time()) if now is None else now
    validate_object(req, 12000)
    state = read(db, pid, v, now)
    if req.get("epoch") != state["epoch"]:
        raise Stale("偏好已更新，请重新获取")
    ops = req.get("changes")
    preview = req.get("preview", False)
    need(
        type(preview) == bool and type(ops) == list and 1 <= len(ops) <= 32,
        "一次请修改 1 至 32 条偏好",
    )
    db.execute("savepoint preferences")
    for row in ops:
        need(
            type(row) == dict
            and set(row) <= {"op", "id", "word", "task", "days", "ref"},
            "偏好内容不合法",
        )
        op = row.get("op")
        event = {"op": op}
        days = row.get("days", 0)
        need(type(days) == int and 0 <= days <= 365, "有效期为 0 至 365 天，0 表示长期")
        if op == "undo":
            ref = row.get("ref")
            need(
                not days
                and type(ref) == int
                and any(e["n"] == ref for e in state["active"]),
                "仅可撤销当前工程尚有效的规则",
            )
            event.update(ref=ref)
        else:
            k = row.get("id")
            need(
                type(k) == str
                and k in registry()
                and op in ("disable", "enable", "alias", "prefer", "avoid"),
                "未知偏好或动作",
            )
            event.update(id=k)
            if op == "alias":
                word = row.get("word")
                need(
                    type(word) == str
                    and re.fullmatch(r"[\u4e00-\u9fffA-Za-z0-9_-]{3,20}", word)
                    and not re.search(r"\d{5}", word),
                    "别名需为 3–20 字的通用短语，不填人名或账号",
                )
                word = norm(word)
                need(
                    not BLOCK.search(word) and not NEG.match(word),
                    "别名不可包含受限操作",
                )
                need(
                    not any(
                        (a in word or word in a) and id != k
                        for a, id in state["aliases"].items()
                    ),
                    "别名与工程内其他动作冲突",
                )
                need(
                    not any(
                        word in terms and key != k for key, terms in index().items()
                    ),
                    "别名与系统动作冲突",
                )
                event.update(word=word)
            if op in ("prefer", "avoid"):
                key = task_hash(row.get("task"))
                need(
                    op != "prefer"
                    or (
                        k not in state["disabled"]
                        and not BLOCK.search(norm(row["task"]))
                    ),
                    "受限操作无法设为首选",
                )
                event.update(key=key)
        db.execute(
            "insert into advisor_pref values(?,?,?,?)",
            (
                pid,
                state["epoch"] + 1,
                compact(event),
                now + 86400 * days if days else 0,
            ),
        )
        state = read(db, pid, v, now)
    if preview:
        db.execute("rollback to preferences")
    db.execute("release preferences")
    return state
