from ..production import (
    spec,
    result,
    text,
    need,
    dump,
    fingerprint,
    upload,
    json,
    expect,
    re,
)
from .v500 import code, transaction

SPEC = spec(
    "断流事件续读",
    "上传脱敏的方舟 SSE 或单页 JSON，按任务归并同编号的新内容。只保留摘要、状态与是否有候选。",
    text("order", "业务号", "ARK-001"),
    text("sid", "会话号", "DEMO"),
    upload("file", "事件文件", ".json,.sse,.txt"),
)


def parse(body):
    need(body and len(body) < 4_000_000, "事件文件须小于 4 MB")
    s = body.decode("utf-8-sig").strip().replace("\r\n", "\n")
    if s.startswith(("{", "[")):
        obj = json.loads(s)
        return (
            (obj.get("data", [obj]), bool(obj.get("next_page")))
            if isinstance(obj, dict)
            else (obj, False)
        )
    items = []
    for block in re.split(r"\n\s*\n", s):
        lines = [
            line[5:].lstrip() for line in block.splitlines() if line.startswith("data:")
        ]
        if lines and lines != ["[DONE]"]:
            items.append(json.loads("\n".join(lines)))
    return items, False


def run(ctx, d):
    order = code(d["order"])
    sid = code(d["sid"])
    events, more = parse(d.get("file"))
    need(type(events) == list and 1 <= len(events) <= 1000, "请提供有效事件批次")
    with transaction(ctx) as db:
        db.execute(
            "create table if not exists ft8_events(pid text,rev int,bid text,sid text,eid text,digest text,category text,changed int,primary key(pid,rev,bid,eid,digest))"
        )
        scope = (ctx.pid, ctx.v, order)
        old = db.execute(
            "select sid from ft8_events where pid=? and rev=? and bid=?", scope
        ).fetchone()
        need(not old or old[0] == sid, "工单已有其他会话")
        count = 0
        for event in events:
            need(
                isinstance(event, dict) and event.get("session_id", sid) == sid,
                "会话不匹配",
            )
            key = code(event.get("id"))
            digest = fingerprint(event)
            kind = expect(event.get("type"))
            content = event.get("content") or []
            flag = (
                ("有候选待核" if re.search("https://", str(content)) else "进度")
                if kind == "agent.message"
                else "空闲"
                if kind == "session.status_idle"
                else "错误待核"
                if "error" in kind
                else "其他"
            )
            prev = db.execute(
                "select 1 from ft8_events where pid=? and rev=? and bid=? and eid=?",
                scope + (key,),
            ).fetchone()
            count += db.execute(
                "insert or ignore into ft8_events values(?,?,?,?,?,?,?,?)",
                scope + (sid, key, digest, flag, int(bool(prev))),
            ).rowcount
        rows = [
            dict(事件=k, 内容版本=n, 候选版本=c)
            for k, n, c in db.execute(
                "select eid,count(*),sum(category='有候选待核') from ft8_events where pid=? and rev=? and bid=? group by eid order by eid",
                scope,
            )
        ]
        need(len(rows) <= 10000, "单任务事件过多")
    dump(
        ctx,
        "events.json",
        dict(records=rows, new=count, requires_page=more, delivered=False),
    )
    return result(
        f"新增 {count} 个内容版本 · 累计 {len(rows)} 个事件",
        rows[-100:],
        (["仍需补读下一页"] if more else []) + ["链接与空闲事件不代表已验片。"],
        new=count,
        more=more,
    )
