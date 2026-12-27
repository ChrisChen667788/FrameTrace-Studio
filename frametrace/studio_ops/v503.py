"""Offline replay of a normalized SSE transcript. Never follows event URLs."""

import json
from ..production import spec, text, upload, need, dump, result
from .v500 import code, positive, transaction

EXAMPLE = 'id: A1\nevent: started\ndata: {"seq":1}\n\nid: A2\nevent: idle\ndata: {"seq":2}\n\n'
SPEC = spec(
    "托管事件重放",
    "上传脱敏 UTF-8 SSE。每条需独立 id、event 和 JSON data，其中 seq 为序号。支持单批及断点续传，留空使用两条教学事件。拒绝直接上传凭据。",
    text("session", "本项目任务号", "DEMO-01"),
    upload("stream", "可选 SSE 事件文件", ".sse,.txt", required=False),
)


def parse(raw, session):
    need(isinstance(raw, bytes) and 0 < len(raw) <= 1_200_000, "文件需在 1.2 MB 以内")
    payload = raw.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    rows = []
    for block in payload.split("\n\n"):
        item = {}
        lines = []
        for line in block.splitlines():
            if not line or line.startswith(":"):
                continue
            k, _, v = line.partition(":")
            if k == "data":
                lines.append(v.lstrip(" "))
            elif k in ("event", "id"):
                item[k] = v.strip()
        if not lines:
            need(not item, "缺少 data")
            continue
        try:
            body = json.loads("\n".join(lines))
        except (ValueError, RecursionError) as e:
            raise ValueError("data 必须为 JSON 对象") from e
        need(
            type(body) == dict and body.get("session", session) == session,
            "会话混入其他任务",
        )
        key = code(item.get("id", body.get("id")))
        kind = code(item.get("event", body.get("type", "message"))).lower()
        index = positive(body.get("seq"), 10**9, 0)
        status = code(body.get("status", kind)).lower()
        if status in {
            "error",
            "failed",
            "timeout",
            "cancelled",
            "canceled",
            "rejected",
        } or kind in {"error", "failed"}:
            flag = "失败"
        elif status in {
            "complete",
            "completed",
            "succeeded",
            "success",
            "artifact",
            "result",
        }:
            flag = "待验片"
        elif status == "idle":
            flag = "空闲"
        else:
            flag = "待确认"
        rows.append((key, index, kind, status, flag))
        need(len(rows) <= 1000, "单批最多 1000 条")
    need(rows, "缺少事件")
    return rows


def run(ctx, d):
    key = code(d["session"])
    raw = d.get("stream")
    if raw is None:
        need(key == "DEMO-01", "非教学任务必须提供文件")
    records = parse(raw if raw is not None else EXAMPLE.encode(), key)
    with transaction(ctx) as db:
        db.execute(
            "create table if not exists ops_stream(pid text,rev integer,sid text,eid text,idx integer,kind text,status text,flag text,primary key(pid,rev,sid,eid))"
        )
        args = (ctx.pid, ctx.v, key)
        for r in records:
            db.execute(
                "insert or replace into ops_stream values(?,?,?,?,?,?,?,?)", args + r
            )
        rows = [
            {"序号": i, "事件": k, "类型": t, "状态": s, "分类": f}
            for k, i, t, s, f in db.execute(
                "select eid,idx,kind,status,flag from ops_stream where pid=? and rev=? and sid=? order by idx,eid",
                args,
            )
        ]
        need(len(rows) <= 10000, "单任务事件数超过 10000")
        seq = [r["序号"] for r in rows]
        need(len(seq) == len(set(seq)), "多个事件使用同一序号")
        gaps = sum(b - a - 1 for a, b in zip(seq, seq[1:]))
        failed = sum(r["分类"] == "失败" for r in rows)
        dump(ctx, "timeline.json", dict(session=key, events=rows, accepted=False))
    return result(
        f"累计 {len(rows)} 个事件 · 失败记录 {failed} 条 · 序列内缺号 {gaps}",
        rows[-200:],
        ["仅解析本机输入的标准化状态。空闲、结束或收到链接均不能代替成片验收。"],
        events=len(rows),
        gaps=gaps,
        failed=failed,
        accepted=False,
    )
