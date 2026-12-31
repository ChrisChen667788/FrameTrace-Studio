"""47. Fold offline SSE records and paged history into one revision-scoped view."""

from ..advisor.cases_core import (
    boolean,
    digest,
    enum,
    integer,
    items,
    need,
    sha,
    text,
    token,
)
from .core import fields, parse


def decode_sse(chunks):
    """Only complete, blank-line-terminated frames are eligible for projection."""
    data = "".join(items(chunks, 512)).replace("\r\n", "\n").replace("\r", "\n")
    need(len(data) <= 512 * 1024, "请缩短一次补读的事件流")
    groups = data.split("\n\n")
    events = []
    for part in groups[:-1]:
        body = []
        event_id = None
        for line in part.split("\n"):
            if line.startswith(":"):
                continue
            key, sep, value = line.partition(":")
            if not sep:
                continue
            value = value.removeprefix(" ")
            if key == "id":
                event_id = token(value)
            if key == "data":
                body.append(value)
        if body:
            event = parse("\n".join(body))
            need(event_id is None or event_id == event["id"], "流事件与正文代号不一致")
            events.append(event)
    return events, bool(groups[-1].strip())


def recover_events(d):
    fields(d, "session context turn live pages", "sse")
    sid = token(d["session"])
    context = token(d["context"])
    turn = integer(d["turn"], 1)
    live = boolean(d["live"])
    events = []
    seen = set()
    cursor = None
    for i, page in enumerate(items(d["pages"], 128, empty=True)):
        fields(page, "cursor next events")
        need(not i or cursor is not None, "已读到末页")
        need(page["cursor"] == cursor and cursor not in seen, "分页不连续或游标重复")
        seen.add(cursor)
        events.extend(items(page["events"], empty=True))
        cursor = token(page["next"]) if page["next"] is not None else None
        need(cursor not in seen or cursor is None, "分页游标循环")
    incomplete = False
    if d.get("sse"):
        received, incomplete = decode_sse(d["sse"])
        events.extend(received)
    latest = {}
    versions = {}
    origins = {}
    duplicates = stale = 0
    for e in items(events, 1500, empty=True):
        fields(e, "id session context turn version kind", "asset message")
        eid = token(e["id"])
        where = (token(e["session"]), token(e["context"]))
        n = integer(e["turn"], 1)
        v = integer(e["version"], 1)
        kind = enum(
            e["kind"],
            (
                "accepted",
                "rejected",
                "reference",
                "candidate",
                "question",
                "failed",
                "idle",
                "progress",
            ),
        )
        if kind in ("candidate", "reference"):
            sha(e["asset"])
        elif "asset" in e:
            raise ValueError("非素材事件不得带入附件")
        if "message" in e:
            text(e["message"], 1000)
        if where != (sid, context):
            need(kind != "accepted", "不得使用其他会话或上下文的受理回执")
            stale += 1
            continue
        need(n <= turn, "事件轮次超前")
        need(origins.setdefault(eid, n) == n, "同一事件跨轮次，不可复用")
        key = eid, v
        body = digest(e)
        if key in versions:
            need(versions[key] == body, "同号同版事件内容冲突")
            duplicates += 1
            continue
        versions[key] = body
        if n != turn:
            stale += 1
            continue
        if kind == "accepted":
            need(live, "离线录音不允许确认受理")
        if eid in latest:
            prior = latest[eid]
            if {prior["kind"], kind} & {"accepted", "rejected"}:
                need(prior["kind"] == kind, "不得用同号更新改写受理结论")
        if eid not in latest or latest[eid]["version"] < v:
            latest[eid] = e
    kinds = {e["kind"] for e in latest.values()}
    need(not {"accepted", "rejected"} <= kinds, "受理结论冲突")
    issues = []
    if cursor:
        issues.append("仍有未读页")
    if incomplete:
        issues.append("流尾不完整，请从最近可识别事件补读")
    if "failed" in kinds or "rejected" in kinds:
        issues.append("本轮有失败或拒绝")
    if "question" in kinds:
        issues.append("等待补充说明")
    candidates = sorted(
        {e["asset"] for e in latest.values() if e["kind"] == "candidate"}
    )
    if len(candidates) > 1:
        issues.append("候选不唯一，需要复核")
    if not candidates:
        issues.append("无本轮候选，空闲或参考资料不能代替交付")
    # Never return query strings, original content, authorization data or signed URLs.
    return {
        "state": "review" if issues else "candidate",
        "issues": issues,
        "accepted": "accepted" in kinds and cursor is None and not incomplete,
        "delivered": False,
        "candidate": None if issues else candidates[0],
        "next": cursor,
        "duplicates": duplicates,
        "stale": stale,
        "events": [
            {"id": eid, "kind": e["kind"], "version": e["version"], "sha256": digest(e)}
            for eid, e in sorted(latest.items())
        ],
    }
