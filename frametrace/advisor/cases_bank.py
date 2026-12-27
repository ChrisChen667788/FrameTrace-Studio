"""Role- and time-bounded simulations for training. No access to a live banking system."""

import re
from datetime import date, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .cases_core import (
    action,
    boolean,
    codes,
    digest,
    enum,
    instant,
    integer,
    items,
    need,
    normalize,
    rows,
    sha,
    text,
    token,
)


def _phrase(raw):
    line = normalize(text(raw, 500))
    need(line, "缺少可见文字")
    return line


def anchor(d):
    index = {}
    for key, r in rows(d["locations"]).items():
        page = integer(r["page"], 1)
        first = _phrase(r["first"])
        second = _phrase(r["second"])
        index[key] = (page, first, second)
    found = []
    rejected = []
    for key, r in rows(d["quotes"]).items():
        page = integer(r["page"], 1)
        phrase = _phrase(r["line"])
        hits = [k for k, (p, a, b) in index.items() if p == page and phrase in (a, b)]
        if "selection" in r:
            selected = token(r["selection"])
            need(selected in hits, "所选位置未命中引文或页码")
            hits = [selected]
        if len(hits) == 1 and index[hits[0]][1] == index[hits[0]][2]:
            found.append({"id": key, "page": page, "location": hits[0]})
        else:
            reason = (
                "missing"
                if not hits
                else ("ambiguous" if len(hits) > 1 else "disagree")
            )
            rejected.append({"id": key, "reason": reason, "candidates": hits})
    return {"ok": not rejected, "anchors": found, "review": rejected}


def rules(d):
    role = token(d["role"])
    at = instant(d["at"])
    ignored = []
    buckets = {}
    for key, rule in rows(d["rules"]).items():
        begin, end = instant(rule["from"]), instant(rule["until"])
        need(begin < end, "条款有效期倒置")
        priority = integer(rule["priority"])
        approved = boolean(rule["approved"])
        if role not in codes(rule["roles"]) or not approved or not begin <= at < end:
            ignored.append(key)
            continue
        group = token(rule["group"])
        buckets.setdefault(group, []).append((priority, key, text(rule["step"])))
    steps = []
    for group, options in buckets.items():
        best = max(p for p, _, _ in options)
        top = [(k, s) for p, k, s in options if p == best]
        need(len({s for _, s in top}) == 1, "同优先级存在冲突条款，须核对原文")
        ignored.extend(k for p, k, _ in options if p < best)
        steps.append({"group": group, "ids": [k for k, _ in top], "step": top[0][1]})
    return {"ok": bool(steps), "steps": steps, "omitted": ignored}


def replay(d):
    role = token(d["role"])
    ticket = token(d["ticket"])
    at = instant(d["at"])
    log = []
    observed = {}
    for key, event in rows(d["events"]).items():
        when = instant(event["occurred"])
        known = instant(event["visible"]) if event["visible"] is not None else None
        need(known is None or known >= when, "可见时间早于事件发生")
        if token(event["ticket"]) != ticket or role not in codes(event["roles"]):
            continue
        if known is None or known > at:
            continue
        state = token(event["state"])
        need(observed.setdefault(when, state) == state, "同一生效时刻的状态互相冲突")
        log.append((when, known, key, state))
    log.sort()
    return {
        "state": log[-1][-1] if log else "待确认",
        "timeline": [
            {"id": key, "occurred": w.isoformat(), "visible": v.isoformat(), "state": s}
            for w, v, key, s in log
        ],
    }


def day(d):
    name = text(d["zone"], 64)
    need(re.fullmatch("[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", name), "请使用机构时区名称")
    try:
        local = instant(d["at"]).astimezone(ZoneInfo(name))
    except ZoneInfoNotFoundError as exc:
        raise ValueError("时区数据库没有该机构时区") from exc
    cut = text(d["rollover"], 5)
    need(re.fullmatch(r"[0-2][0-9]:[0-5][0-9]", cut), "请按 HH:MM 填写日切时刻")
    start = local.date() - timedelta(days=int(local.time() < time.fromisoformat(cut)))
    opened, closed = (
        {date.fromisoformat(v) for v in codes(d[k], empty=True)}
        for k in ("open", "closed")
    )
    need(not opened.intersection(closed), "同日同时标为休息日和补班日")
    path = []
    for i in range(32):
        t = start - timedelta(days=i)
        reason = (
            "补班"
            if t in opened
            else "休息"
            if t in closed
            else "周末"
            if t.weekday() > 4
            else "工作日"
        )
        path.append({"day": t.isoformat(), "kind": reason})
        if reason in ("补班", "工作日"):
            return {
                "local": local.isoformat(),
                "business_day": t.isoformat(),
                "trace": path,
            }
    raise ValueError("连续回溯 32 天无可用日期，请核实机构日历")


def resolve(d):
    intent = enum(d["intent"], ("consult", "period", "whole"))
    customer, card, bill = map(token, (d["customer"], d["card"], d["bill"]))
    target = token(d["plan"]) if d.get("plan") is not None else None
    shortlist = []
    for key, row in rows(d["plans"]).items():
        if (customer, card, bill) != (
            token(row["customer"]),
            token(row["card"]),
            token(row["bill"]),
        ):
            continue
        if target is not None and key != target:
            continue
        state = enum(row["prior"], ("none", "consulted", "processed"))
        shortlist.append({"id": key, "prior": state})
    if len(shortlist) != 1:
        return {
            "ok": False,
            "action": "补问计划编号" if shortlist else "核对客户、卡或账单",
            "candidates": shortlist,
        }
    prior = shortlist[0]["prior"]
    action_name = {
        "consult": "只读咨询",
        "period": "核对本期范围",
        "whole": "核对整笔范围",
    }[intent]
    if prior == "processed" and intent != "consult":
        action_name = "已办理，复核回执"
    return {"ok": True, "action": action_name, "candidates": shortlist}


def retries(d):
    requests = {}
    resources = {}
    owners = {}
    outcomes = []
    for r in items(d["attempts"]):
        actor, req, resource, payload = map(
            token, (r["actor"], r["request"], r["resource"], r["payload"])
        )
        create, read = boolean(r["can_create"]), boolean(r["can_read"])
        signature = (resource, payload)
        idem = (actor, req)
        if not create:
            result = "denied"
        elif idem in requests:
            result = "conflict" if requests[idem] != signature else "reused"
        elif resource in resources:
            result = "occupied"
        else:
            result = "created"
            owners[resource] = idem
            resources[resource] = f"SIM-{len(resources) + 1:03}"
        if result in ("created", "occupied"):
            requests[idem] = signature
        if not read and result in ("created", "occupied", "reused"):
            outcomes.append({"request": req, "state": "restricted"})
        else:
            item = {"request": req, "state": result}
            if result in ("created", "reused") and read:
                if owners[resource] == idem:
                    item["receipt"] = resources[resource]
                else:
                    item["state"] = "occupied"
            outcomes.append(item)
    return {"outcomes": outcomes}


def late(d):
    session, context = token(d["session"]), token(d["context"])
    revision = integer(d["revision"], 1)
    live = boolean(d["live"])
    seen = {}
    stale = 0
    for result in items(d["results"], empty=True):
        pair = token(result["session"]), token(result["context"])
        rev = integer(result["revision"], 1)
        state = enum(result["state"], ("accepted", "suggested", "rejected"))
        key = (*pair, rev)
        need(seen.setdefault(key, state) == state, "同一请求包含矛盾回执")
        if pair != (session, context):
            need(state != "accepted", "跨会话或跨上下文不能确认受理")
            stale += 1
            continue
        need(rev <= revision, "收到未来请求结果")
        if rev < revision:
            stale += 1
            continue
        need(live or state != "accepted", "离线录音不得确认受理")
    state = seen.get((session, context, revision), "pending")
    return {"state": state, "accepted": state == "accepted", "discarded": stale}


_MARKER = re.compile(
    r"答案|题解|正确选项|正确项|讲师|教师|参考解答|标准解|答案解析|解析|answer|solution|correct|teacher|instructor|rationale|explanation|eventlog|事件日志|答案键"
)


def _scan(obj, private):
    hits = []
    visited = 0

    def walk(value, level=0):
        nonlocal visited
        visited += 1
        need(level <= 16 and visited <= 5000, "学员包层次或条目过多")
        if type(value) is dict:
            for k, v in value.items():
                walk(k, level + 1)
                walk(v, level + 1)
        elif type(value) is list:
            for child in value:
                walk(child, level + 1)
        elif isinstance(value, str):
            need(len(value) <= 6000, "请分段检查")
            norm = normalize(value)
            flat = re.sub(r"[\W_]+", "", norm)
            if _MARKER.search(flat) or any(p in norm for p in private):
                hits.append(visited)
        else:
            need(type(value) in (bool, int, float, type(None)), "请使用教学材料清单")

    walk(obj)
    return {"ok": not hits, "positions": hits, "checked": visited}


def leaks(d):
    need(type(d["package"]) in (list, dict) and d["package"], "缺少待扫描包")
    private = [_phrase(x) for x in items(d["private"], 64, empty=True)]
    return _scan(d["package"], private)


def quiz(d):
    role = enum(d["role"], ("student", "teacher"))
    questions = []
    explanations = []
    for key, q in rows(d["questions"]).items():
        options = rows(q["options"])
        need(2 <= len(options) <= 12, "须提供两个至十二个选项")
        choices = [{"id": k, "label": text(o["label"])} for k, o in options.items()]
        need(len({_phrase(o["label"]) for o in choices}) == len(choices), "重复选项")
        right = token(q["answer"])
        need(right in options, "题解未指向有效选项")
        prompt = text(q["prompt"], 400)
        need(
            _phrase(options[right]["label"]) not in _phrase(prompt)
            and not re.search(
                r"(?:选|选项|应选|勾选|填入)"
                + re.escape(_phrase(right))
                + r"(?![a-z0-9])",
                _phrase(prompt),
            ),
            "题干包含正确选项",
        )
        questions.append({"id": key, "prompt": prompt, "options": choices})
        explanations.append(
            {"id": key, "answer": right, "basis": text(q["basis"], 500)}
        )
    need(_scan(questions, [])["ok"], "公开题卷出现题解或讲师标记")
    public = {"questions": questions}
    return {**public, "explanations": explanations} if role == "teacher" else public


def reopen(d):
    original = rows(d["manifest"])
    failures = []

    def check(seq, role):
        actual = rows(seq)
        if list(actual) != list(original):
            failures.append({"role": role, "error": "sequence"})
        for k, entry in actual.items():
            if k not in original:
                continue
            expected = original[k]
            fields = {"id", "question_sha"}
            if role == "teacher":
                fields.add("answer_sha")
            if set(entry) != fields:
                failures.append({"id": k, "role": role, "error": "scope"})
            for field in sorted(fields - {"id"}):
                if field not in entry or sha(entry[field]) != sha(expected[field]):
                    failures.append({"id": k, "role": role, "error": field})

    for rec in original.values():
        need(
            sha(rec["question_sha"]) != sha(rec["answer_sha"]),
            "题卷与题解不可共用同一摘要",
        )
    need(
        not (
            {v["question_sha"] for v in original.values()}
            & {v["answer_sha"] for v in original.values()}
        ),
        "清单含跨题混用的题解",
    )
    check(d["student"], "student")
    check(d["teacher"], "teacher")
    return {"ok": not failures, "issues": failures, "manifest": digest(d["manifest"])}


_AT = "2025-01-06T02:00:00+08:00"
_AGENT = {"role": "desk", "at": _AT}
_QUIZ = [
    {
        "id": "Q1",
        "prompt": "回执到达前应展示什么状态？",
        "options": [{"id": "A", "label": "待确认"}, {"id": "B", "label": "已受理"}],
        "answer": "A",
        "basis": "以回执可见时点为准",
    }
]
_PUBLIC = quiz({"role": "student", "questions": _QUIZ})["questions"]
_KEYS = quiz({"role": "teacher", "questions": _QUIZ})["explanations"]
_MANIFEST = [
    {"id": q["id"], "question_sha": digest(q), "answer_sha": digest(k)}
    for q, k in zip(_PUBLIC, _KEYS)
]
_ATTEMPT = {
    "actor": "A",
    "request": "R1",
    "resource": "course-1",
    "payload": "v1",
    "can_create": True,
    "can_read": True,
}
_SESSION = {"session": "S1", "context": "C1", "revision": 2}

ACTIONS = {
    "bank_anchor": action(
        "双引擎页行定位",
        "在同页两份提取结果中定位引文，歧义时用框选编号消歧。",
        anchor,
        {
            "locations": [
                {
                    "id": "P1R1",
                    "page": 1,
                    "first": "核对生效时刻",
                    "second": "核对生效时刻",
                }
            ],
            "quotes": [{"id": "K1", "page": 1, "line": "核对生效时刻"}],
        },
        "原文定位 双引擎 页码 行号 文本锚点 框选 歧义",
        "n057",
    ),
    "bank_rules": action(
        "岗位与条款有效期",
        "核对观察时点、审批、岗位与同类步骤优先级。",
        rules,
        dict(
            **_AGENT,
            rules=[
                {
                    "id": "R1",
                    "from": "2025-01-01T00:00:00Z",
                    "until": "2025-03-01T00:00:00Z",
                    "approved": True,
                    "priority": 2,
                    "roles": ["desk"],
                    "group": "identity",
                    "step": "核对模拟标识",
                }
            ],
        ),
        "岗位权限 生效时间 条款失效 审核状态 业务时态 适用规则",
        "n067",
    ),
    "bank_replay": action(
        "事件与回执时点回放",
        "按指定工单、岗位和观察时刻过滤已知事件。",
        replay,
        dict(
            **_AGENT,
            ticket="T1",
            events=[
                {
                    "id": "E1",
                    "ticket": "T1",
                    "roles": ["desk"],
                    "occurred": "2025-01-05T15:59:00Z",
                    "visible": "2025-01-05T18:00:00Z",
                    "state": "已确认",
                }
            ],
        ),
        "跨日回放 回执可见 事件发生 观察时点 工单状态 跨时区",
        "n070 v417",
    ),
    "bank_day": action(
        "日切与补班回溯",
        "从机构本地日切向前寻找适用工作日。",
        day,
        {
            "zone": "Asia/Shanghai",
            "at": _AT,
            "rollover": "03:00",
            "open": ["2025-01-04"],
            "closed": [],
        },
        "业务日期 营业日 机构时区 日切 调休 补班 节假日",
        "v417",
    ),
    "bank_resolve": action(
        "分期计划问询定位",
        "区分咨询、处理本期和处理整笔，按匿名对象核对历史。",
        resolve,
        {
            "intent": "period",
            "customer": "U1",
            "card": "C1",
            "bill": "B1",
            "plans": [
                {
                    "id": "P1",
                    "customer": "U1",
                    "card": "C1",
                    "bill": "B1",
                    "prior": "consulted",
                }
            ],
        },
        "前次咨询 已办理 分期计划 本期 整笔 同月多笔 账单 坐席问询",
        "v417",
    ),
    "bank_retries": action(
        "活动提交重试沙盘",
        "演练同一业务主键上的重复提交、竞争与读取范围。",
        retries,
        {
            "attempts": [
                dict(_ATTEMPT),
                dict(_ATTEMPT),
                dict(_ATTEMPT, actor="B", request="R2"),
            ]
        },
        "活动编排 幂等 业务主键 重复提交 重试 抢占",
        "v417",
    ),
    "bank_late": action(
        "坐席迟到提示过滤",
        "核对会话、上下文、修订和实时受理状态。",
        late,
        dict(
            **_SESSION,
            live=True,
            results=[
                dict(_SESSION, revision=1, state="suggested"),
                dict(_SESSION, state="accepted"),
            ],
        ),
        "迟到提示 异步回执 会话切换 离线录音 受理 坐席辅助",
        "v417",
    ),
    "bank_quiz": action(
        "讲师与学员分卷",
        "按受众输出公开题卷或带独立题解的讲师卷。",
        quiz,
        {"role": "student", "questions": _QUIZ},
        "随片练习 师生分包 题库 讲师卷 学员卷 题解",
        "n071 v417",
    ),
    "bank_leaks": action(
        "学员包泄露筛查",
        "检查隐藏字段、题解标记、文件名与指定敏感值，仅报告序位。",
        leaks,
        {"package": {"questions": _PUBLIC}, "private": ["示例内部标识"]},
        "答案泄露 学员包 题解注入 讲师备注 事件日志 隔离检查",
        "n071 v419",
    ),
    "bank_reopen": action(
        "师生双包复开核验",
        "按交接清单核对接收方题序、摘要与题解归属。",
        reopen,
        {
            "manifest": _MANIFEST,
            "student": [
                {"id": v["id"], "question_sha": v["question_sha"]} for v in _MANIFEST
            ],
            "teacher": [dict(v) for v in _MANIFEST],
        },
        "接收方复开 异目录 题解归属 双包交接 题目缺失 验包",
        "n072 v419",
    ),
}
