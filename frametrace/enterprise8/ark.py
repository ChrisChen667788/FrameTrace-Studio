"""Opt-in text-only client for https://docs.volcengine.com/docs/ark/knowledge-video-api-guide?lang=zh
No outbound operation is reachable from the workbench. A single CLI mutation requires
explicit acknowledgement and a durable idempotency journal. Never print response text.
"""

import argparse
import json
import os
import re
import sqlite3
import time
from contextlib import closing, nullcontext
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from ..production import expect, fingerprint, iso, need
from ..studio_ops.v500 import code, positive
from .events import identifiers as sid
from .events import project

URL = "https://ark.cn-beijing.volces.com/api/v3"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def plan(order, title, prompt, round_no=1):
    title = expect(title, 80)
    prompt = expect(prompt, 32000)
    order = code(order)
    need(
        not re.search(
            r"(?i)(https?://|bearer\s|api[_ -]?key\s*[:=]|/users/|/volumes/|data:[^,]+;base64)",
            prompt + " " + title,
        ),
        "仅支持已脱敏的纯文字，不接受凭据、地址或本机路径",
    )
    positive(round_no)
    body = dict(
        create=dict(
            scene="knowledge-video",
            title=title,
            tags=[dict(key="client_job_id", value=order)],
        ),
        submit=dict(
            events=[dict(type="user.message", content=[dict(type="text", text=prompt)])]
        ),
    )

    # Preserve meter's first-turn IDs. A new round gets a new order and event.
    token = [order, body] if round_no == 1 else [order, body, round_no]
    body["submit"]["events"][0]["id"] = "evt-" + fingerprint(token)[:32]
    return body


class ServiceError(ValueError):
    """Read only bounded, expected fields. Do not copy remote text into logs."""

    def __init__(self, status, reason="", retry_after=None):
        self.status = status
        self.reason = (
            reason
            if reason
            in ("QueueFull", "QueuePaused", "ServiceUnavailable", "RateLimitExceeded")
            else "Unknown"
        )
        delay = str(retry_after)
        self.retry_after = int(delay) if re.fullmatch(r"[0-9]{1,9}", delay) else None
        super().__init__(f"HTTP {status} {self.reason}，请核对受理状态和账单")

    @property
    def rejected(self):
        return (self.status, self.reason) in (
            (429, "QueueFull"),
            (503, "QueuePaused"),
            (429, "RateLimitExceeded"),
        )


def service_error(error):
    reason, delay = "", error.headers.get("Retry-After") if error.headers else None
    if error.headers and "json" in error.headers.get("Content-Type", "").lower():
        try:
            raw = json.loads(error.read(16384))
            issue = raw.get("error", {})
            reason = issue.get("code")
            delay = delay or issue.get("retry_after") or raw.get("retry_after")
        except (AttributeError, ValueError, TypeError, OSError):
            pass
    return ServiceError(error.code, reason, delay)


def remote(method, path, payload=None):
    key = os.getenv("ARK_API_KEY")
    need(key, "未配置服务端 API 凭据")
    need(path.startswith("/sessions") and method in ("GET", "POST"), "接口不支持")
    req = Request(
        URL + path,
        json.dumps(payload, ensure_ascii=False).encode() if payload else None,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
        method=method,
    )
    try:
        with build_opener(NoRedirect(), ProxyHandler({})).open(req, timeout=30) as r:
            data = r.read(4_000_001)
            need(len(data) <= 4_000_000, "返回体过大")
            obj = json.loads(data)
            need(isinstance(obj, dict), "未知响应结构")
            return obj
    except HTTPError as e:
        with e:
            raise service_error(e) from None
    except Exception:
        raise ValueError("请求状态未知，请先核实。不会自动重投。") from None


def pages(call, path, n=50, *, only_users=False):
    seen = set()
    page = None
    for _ in range(n):
        args = [("limit", "20")]
        if path.endswith("/events"):
            args.extend(
                [
                    ("types", "user.message"),
                    *(
                        []
                        if only_users
                        else [
                            ("types", "agent.message"),
                            ("types", "session.status_idle"),
                        ]
                    ),
                    ("order", "desc"),
                ]
            )
        if page:
            args.append(("page", page))
        data = call("GET", path + "?" + urlencode(args))
        need(
            isinstance(data, dict)
            and type(data.get("data")) is list
            and all(type(e) is dict for e in data["data"]),
            "分页格式错误",
        )
        yield data["data"]
        page = data.get("next_page")
        if not page:
            return
        need(
            type(page) is str and len(page) <= 4096 and page not in seen,
            "分页令牌重复或无效",
        )
        seen.add(page)
    raise ValueError("超出分页上限，不自动判断唯一任务")


def candidate_ids(order, call=remote):
    ids = set()
    for page in pages(call, "/sessions"):
        for x in page:
            if {"key": "client_job_id", "value": order} in (
                x.get("tags") or []
            ) and x.get("scene") == "knowledge-video":
                ids.add(sid(x["id"]))
    return sorted(ids)


def journal(db):
    db.execute(
        "create table if not exists ack(order_id text primary key, digest text not null, hold int, state text, sid text, receipt text)"
    )

    db.execute(
        """create table if not exists ark_intent(
           order_id text primary key, turn integer not null, client_event text unique,
           content_digest text not null, resume_after integer not null default 0)"""
    )
    db.execute(
        """create table if not exists ark_trace(
           seq integer primary key, order_id text, stage text, stamp int)"""
    )

    db.execute(
        """create table if not exists ark_first_seen(
           order_id text, eid text, stamp text not null, primary key(order_id,eid))"""
    )


def trace(db, order, stage):
    db.execute(
        "insert into ark_trace(order_id,stage,stamp) values(?,?,?)",
        (order, stage, int(time.time())),
    )


def state(db, order):
    return db.execute(
        "select state,sid,receipt from ack where order_id=?", (order,)
    ).fetchone()


def _new_session(db, order, ref):
    with db:
        db.execute("begin immediate")
        need(
            not db.execute(
                "select 1 from ack where sid=? and order_id<>?", (ref, order)
            ).fetchone(),
            "会话已绑定其他意图，请人工核对",
        )
        need(
            db.execute(
                "update ack set state='created',sid=? where order_id=? and state='create_unknown'",
                (ref, order),
            ).rowcount
            == 1,
            "会话状态变化",
        )
        trace(db, order, "created")


def _accepted(db, order, receipt):
    with db:
        updated = db.execute(
            "update ack set state='accepted',receipt=? where order_id=? and state='submit_unknown'",
            (receipt, order),
        ).rowcount
        if updated:
            trace(db, order, "accepted")
        else:
            row = state(db, order)
            need(row[0] == "accepted" and row[2] == receipt, "回执冲突，请人工核对")
    return state(db, order)


def transact(
    db,
    order,
    body,
    hold,
    cap,
    call=remote,
    *,
    round_no=1,
    retry_rejected=False,
    return_existing=True,
):
    """Commit intent before either POST. Only an explicit queue rejection is retryable."""
    order = code(order)
    positive(hold)
    positive(cap)
    try:
        event = body["submit"]["events"][0]
        expected = plan(
            order, body["create"]["title"], event["content"][0]["text"], round_no
        )
    except (KeyError, IndexError, TypeError):
        raise ValueError("纯文本委托格式错误") from None
    need(body == expected, "业务号、轮次、内容或事件号不一致")
    body = expected
    event = body["submit"]["events"][0]
    digest = fingerprint(body)
    with db:
        db.execute("begin immediate")
        journal(db)
        prev = db.execute(
            "select digest,hold,state from ack where order_id=?", (order,)
        ).fetchone()
        if prev:
            need(prev[0] == digest and prev[1] == hold, "原单内容或预占不一致")
            if prev[2] == "accepted":
                need(return_existing, "此意图已受理，请查原单")
                return state(db, order)
            if prev[2] == "queue_rejected":
                when = db.execute(
                    "select resume_after from ark_intent where order_id=?", (order,)
                ).fetchone()
                need(
                    retry_rejected is True and when and time.time() >= when[0],
                    "队列未接收，等待恢复并明确核准原单重试",
                )
                db.execute("update ack set state='created' where order_id=?", (order,))
            else:
                need(prev[2] == "created", "提交结果未知，请查单，禁止自动重投")
        else:
            total = db.execute("select coalesce(sum(hold),0) from ack").fetchone()[0]
            need(total + hold <= cap, "超过本账本累计预算")
            db.execute(
                "insert into ack values(?,?,?,?,null,null)",
                (order, digest, hold, "create_unknown"),
            )
            db.execute(
                "insert into ark_intent(order_id,turn,client_event,content_digest) values(?,?,?,?)",
                (order, round_no, event["id"], fingerprint(event["content"])),
            )
            trace(db, order, "create_unknown")
    if not prev:
        response = call("POST", "/sessions", body["create"])
        need(isinstance(response, dict), "创建响应待核")
        _new_session(db, order, sid(response.get("id")))
    with db:
        need(
            db.execute(
                "update ack set state='submit_unknown' where order_id=? and state='created'",
                (order,),
            ).rowcount
            == 1,
            "提交冲突",
        )
        ref = sid(state(db, order)[1])
        trace(db, order, "submit_unknown")
    try:
        info = call("POST", "/sessions/" + ref + "/events", body["submit"])
    except ServiceError as exc:
        with db:
            trace(db, order, f"{exc.status}/{exc.reason}")
            if exc.rejected:
                if db.execute(
                    "update ack set state='queue_rejected' where order_id=? and state='submit_unknown'",
                    (order,),
                ).rowcount:
                    db.execute(
                        "update ark_intent set resume_after=? where order_id=?",
                        (int(time.time()) + (exc.retry_after or 30) + 1, order),
                    )
        raise
    events = info.get("data") if isinstance(info, dict) else None
    need(
        type(events) is list and len(events) == 1 and type(events[0]) is dict,
        "用户消息受理待核",
    )
    event = events[0]
    need(
        event.get("type", "user.message") == "user.message"
        and event.get("session_id", ref) == ref,
        "回执会话或消息类型不符",
    )
    return _accepted(db, order, sid(event.get("id")))


def recover(db, order, call=remote):
    """Only GETs. Absence of an exact match is not evidence of non-acceptance."""
    order = code(order)
    journal(db)
    row = state(db, order)
    need(row, "找不到委托")
    if row[0] == "create_unknown":
        ids = candidate_ids(order, call)
        need(len(ids) == 1, "未找到唯一会话，请人工核实")
        _new_session(db, order, ids[0])
    elif row[0] == "submit_unknown":
        intent = db.execute(
            "select client_event,content_digest from ark_intent where order_id=?",
            (order,),
        ).fetchone()
        need(intent, "旧单缺少事件标识，请人工核实")
        ref = sid(row[1])
        found = set()
        for page in pages(call, "/sessions/" + ref + "/events", only_users=True):
            for item in page:
                need(item.get("session_id", ref) == ref, "会话不符")
                if item.get("type") != "user.message" or item.get("id") != intent[0]:
                    continue
                content = item.get("content")
                need(
                    content is None or fingerprint(content) == intent[1],
                    "相同事件号内容变化，请人工核实",
                )
                found.add(item["id"])
        need(len(found) == 1, "未找到本次提交的确切事件，请转人工核实")
        return _accepted(db, order, intent[0])
    return state(db, order)


def history(db, order, call):
    row = state(db, order)
    need(row and row[1], "没有已知会话")
    ref = sid(row[1])
    intent = db.execute(
        "select client_event from ark_intent where order_id=?", (order,)
    ).fetchone()
    anchors = {row[2], intent[0] if intent else None} - {None}
    events = [
        event for page in pages(call, "/sessions/" + ref + "/events") for event in page
    ]
    # Finish network reads before acquiring a write lock. A signed link that
    # arrives late must not promote an older draft to a candidate this turn.
    outer = db.in_transaction
    with nullcontext() if outer else db:
        if not outer:
            db.execute("begin immediate")
        origins = {
            eid: iso(ts)
            for eid, ts in db.execute(
                "select eid,stamp from ark_first_seen where order_id=?", (order,)
            )
        }
        previous = origins.copy()
        rows = list(project(events, ref, anchors, origins))
        db.executemany(
            """insert into ark_first_seen values(?,?,?)
               on conflict(order_id,eid) do update set stamp=excluded.stamp""",
            [
                (order, eid, ts.isoformat())
                for eid, ts in origins.items()
                if previous.get(eid) != ts
            ],
        )
    return rows


def main():
    p = argparse.ArgumentParser(
        description="仅限经授权的脱敏文字。提交后供应商可能计费；本机预算不是供应商硬限额。"
    )
    p.add_argument("action", choices=["send", "lookup", "history"])
    p.add_argument("job", type=Path)
    p.add_argument("--ledger", type=Path, required=True)
    p.add_argument("--approve", action="store_true")
    p.add_argument("--retry-rejected", action="store_true")
    a = p.parse_args()
    need(a.approve, "请确认联网、材料范围和供应商费用")
    job = json.loads(a.job.read_text())
    key = code(job["order"])
    turn = positive(job.get("round_no", 1))
    body = plan(key, job["title"], job["prompt"], turn)
    need(not a.ledger.is_symlink(), "请选择专用本地账本")
    with closing(sqlite3.connect(a.ledger, timeout=4)) as db:
        need(
            not db.execute(
                "select 1 from sqlite_master where name in ('revision','bridge86')"
            ).fetchone(),
            "请使用独立账本，工作区工单须通过 meter 操作",
        )
        journal(db)
        if a.action == "send":
            transact(
                db,
                key,
                body,
                job["hold"],
                job["cap"],
                round_no=turn,
                retry_rejected=a.retry_rejected,
            )
        elif a.action == "lookup":
            recover(db, key)
        if a.action == "history":
            print(json.dumps(history(db, key, remote), ensure_ascii=False))
        else:
            print(state(db, key)[0])


if __name__ == "__main__":
    main()
