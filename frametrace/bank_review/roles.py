"""Role, time and object constraints for local course review (42–45)."""

import re
from datetime import date, datetime, time
from html import escape
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..advisor import cases_bank as legacy
from ..advisor.cases_core import (
    boolean,
    codes,
    digest,
    enum,
    instant,
    integer,
    items,
    need,
    rows,
    text,
    token,
)
from .core import artifact, fields


def active(scope, grant, at, operation):
    """An input policy is a teaching snapshot and never a real credential."""
    scoped = "tenant project actor role"
    fields(scope, scoped + " revision")
    fields(
        grant,
        scoped + " revision from until operations revoked online",
        "offline_until",
    )
    now = instant(at)
    start, end = instant(grant["from"]), instant(grant["until"])
    need(start < end, "授权时间倒置")
    offline = instant(grant["offline_until"]) if grant.get("offline_until") else None
    need(offline is None or start <= offline <= end, "离线权限超出有效期")
    same = all(token(scope[k]) == token(grant[k]) for k in scoped.split())
    version = integer(scope["revision"], 1) == integer(grant["revision"], 1)
    live = boolean(grant["online"]) or (
        operation == "play" and offline is not None and now < offline
    )
    return bool(
        same
        and version
        and start <= now < end
        and not boolean(grant["revoked"])
        and live
        and operation in codes(grant["operations"], empty=True)
    )


def checked_chunks(authorization, scope, source, *, roles):
    """Stream only under a server-injected live enterprise8 authorization.

    The session and policy must be obtained on the server. They never come
    from the preview JSON endpoint. Recheck *after* each potentially slow read.
    """
    need(bool(roles), "未指定允许交付的岗位")

    def check():
        authorization.check()
        rule = authorization.rule
        need(
            (rule.tenant, rule.pid, rule.name, rule.role)
            == tuple(scope[k] for k in ("tenant", "project", "actor", "role"))
            and rule.role in roles,
            "当前账号无权读取",
        )

    check()
    for part in source:
        check()
        need(type(part) is bytes and len(part) <= 1024**2, "请分段读取")
        yield part


def permissions(d):
    fields(d, "scope grant operation at rules", "recheck")
    operation = enum(d["operation"], ("submit", "download", "play"))
    scope = d["scope"]
    for current in [d["grant"], d.get("recheck", d["grant"])]:
        if not active(scope, current, d["at"], operation):
            return {
                "state": "denied",
                "issues": ["角色、工程或授权状态已变，请回到审批页"],
                "steps": [],
            }
    result = legacy.rules({"role": scope["role"], "at": d["at"], "rules": d["rules"]})
    return {
        "state": "preview" if result["ok"] else "denied",
        "issues": [] if result["ok"] else ["当前时点无适用条款"],
        "steps": result["steps"],
        "omitted": result["omitted"],
        "snapshot": digest(d),
    }


def replay(d):
    fields(d, "ticket role events at", "times")
    at = instant(d["at"])
    times = [instant(t) for t in items(d.get("times", [d["at"]]), 100)]
    need(times == sorted(times) and times[-1] <= at, "仅可顺序回放观察时间内的状态")
    changes = {}
    for e in items(d["events"]):
        fields(e, "ticket roles state occurred visible id")
        when = instant(e["occurred"])
        token(e["id"])
        token(e["ticket"])
        token(e["state"])
        codes(e["roles"])
        if e["visible"] is not None:
            need(instant(e["visible"]) >= when, "回执早于事件")
        if e["ticket"] == d["ticket"] and d["role"] in e["roles"]:
            need(changes.setdefault(when, e["state"]) == e["state"], "同刻冲突")
    current = legacy.replay(d)
    frames = [
        {
            "at": v.isoformat(),
            "state": legacy.replay({**d, "at": v.isoformat()})["state"],
        }
        for v in times
    ]
    # A static, shareable snapshot must not contain future or other-role states.
    height = 88 + len(current["timeline"]) * 38
    svg = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1050" height="{height}" role="img" aria-label="回执时点">'
            f'<rect width="100%" height="100%" fill="#112432"/><g fill="#d4f4ee" font-family="sans-serif" font-size="15">'
            f'<text x="24" y="25">{escape(d["ticket"])} · 观察时刻 {at.isoformat()} · {escape(current["state"])}</text>'
            '<text x="24" y="58">事件发生</text><text x="392" y="58">证据可见</text><text x="760" y="58">可讲解状态</text>'
        )
    ]
    for i, e in enumerate(current["timeline"]):
        y = 90 + 38 * i
        svg.append(
            f'<path stroke="#5bb7bc" d="M24 {y + 6}H1020"/><text x="24" y="{y}">{e["occurred"]}</text><text x="392" y="{y}">{e["visible"]}</text><text x="760" y="{y}">{escape(e["state"])}</text>'
        )
    svg.append("</g></svg>")
    # Equal one-second steps for review, labels carry the original timestamps.
    animation = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1050" height="170" role="img" aria-label="观察时点回放"><rect fill="#112432" width="100%" height="100%"/>'
    ]
    for i, f in enumerate(frames):
        evidence = [
            row for row in current["timeline"] if instant(row["visible"]) <= times[i]
        ]
        row = evidence[-1] if evidence else None
        note = (
            f"发生 {row['occurred']} · 可核对 {row['visible']}"
            if row
            else "当前时点暂无可见凭据"
        )
        animation.append(
            f'<g id="frame-{i + 1}" font-family="sans-serif" visibility="hidden"><set attributeName="visibility" to="visible" begin="{i}s" dur="1s" fill="{"freeze" if i == len(frames) - 1 else "remove"}"/>'
            f'<text x="24" y="42" font-size="20" fill="#d4f4ee">观察 {f["at"]} · {i + 1}/{len(frames)}</text>'
            f'<text x="24" y="85" font-size="26" fill="#5bb7bc">{escape(f["state"])}</text>'
            f'<text x="24" y="133" font-size="19" fill="#d4f4ee">{note}</text></g>'
        )
    animation.append("</svg>")
    return {
        "state": "replay",
        "issues": [],
        "observed": current,
        "frames": frames,
        "artifacts": [
            artifact("replay.svg", "image/svg+xml", "".join(svg).encode()),
            artifact(
                "review-sequence.svg", "image/svg+xml", "".join(animation).encode()
            ),
        ],
    }


def business_day(d):
    fields(d, "at institution", "calendar revision")
    at = instant(d["at"])
    token(d["institution"])
    c = d.get("calendar")
    if c is None:
        return {"state": "pending", "issues": ["缺机构核准日历"], "trace": []}
    fields(c, "institution revision approved zone rollover open closed since through")
    if (
        not boolean(c["approved"])
        or token(c["institution"]) != d["institution"]
        or token(c["revision"]) != token(d["revision"])
    ):
        return {"state": "pending", "issues": ["日历失效或机构不符"], "trace": []}
    name = text(c["zone"], 64)
    need(re.fullmatch("[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*", name), "请核对机构时区名称")
    try:
        zone = ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValueError("本机没有该机构时区") from exc
    begin, end = (date.fromisoformat(c[k]) for k in ("since", "through"))
    need(begin <= end, "日历有效期倒置")
    for k in ("open", "closed"):
        overrides = codes(c[k], empty=True)
        for value in overrides:
            day = date.fromisoformat(value)
            need(
                day.isoformat() == value and begin <= day <= end,
                "例外日不在有效期或非标准日期",
            )
    cut = text(c["rollover"], 5)
    need(re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", cut), "日切须为 HH:MM")
    local = at.astimezone(zone)
    boundary = datetime.combine(local.date(), time.fromisoformat(cut), zone)
    # A missing or duplicated wall-clock instant needs an institutional policy.
    need(
        boundary.utcoffset() == boundary.replace(fold=1).utcoffset(),
        "当日日切处于夏令时跳变区间",
    )
    result = legacy.day({**c, "at": d["at"]})
    if not begin <= date.fromisoformat(result["business_day"]) <= local.date() <= end:
        return {
            "state": "pending",
            "issues": ["日历覆盖不完整，索取核准表"],
            "trace": [],
        }
    return {
        "state": "preview",
        "issues": [],
        **result,
        "revision": c["revision"],
        "calendar_sha": digest(c),
    }


def clarify(d):
    fields(d, "customer intents plans", "card bill plan cursor")
    customer = token(d["customer"])
    plan_index = rows(d["plans"])
    scoped = []
    for p in plan_index.values():
        fields(p, "id customer card bill prior")
        for k in ("card", "bill", "customer"):
            token(p[k])
        enum(p["prior"], ("none", "consulted", "processed"))
        if p["customer"] == customer:
            scoped.append(p)
    intents = codes(d["intents"], empty=True)
    need(set(intents) <= {"consult", "period", "whole"}, "请选择咨询、本期或整笔")

    def ask(reason, options=None):
        return {
            "state": "clarify",
            "issues": [reason],
            "candidates": options or [],
            "executed": False,
        }

    if len(intents) != 1:
        return ask("明确咨询、本期或整笔的唯一意图")
    if not scoped:
        return ask("请人工核对客户范围")
    for k in ("card", "bill"):
        options = sorted({p[k] for p in scoped})
        if not d.get(k):
            return ask("请选择卡" if k == "card" else "请选择账单", options)
        scoped = [p for p in scoped if p[k] == token(d[k])]
        if not scoped:
            return ask("检查客户、卡和账单归属")
    cursor = digest([customer, d["card"], d["bill"], intents[0], scoped])
    if "cursor" in d and d["cursor"] != cursor:
        return ask("范围已变化，清空所选计划后重新查询")
    if len(scoped) > 1 and d.get("cursor") != cursor:
        return {**ask("请选择本次计划", [s["id"] for s in scoped]), "cursor": cursor}
    if d.get("plan") and d["plan"] not in [p["id"] for p in scoped]:
        return ask("所选计划不属于本次账单")
    result = legacy.resolve({**d, "intent": intents[0], "plans": scoped})
    return {
        "state": "preview" if result["ok"] else "clarify",
        "issues": [] if result["ok"] else [result["action"]],
        "cursor": cursor,
        "executed": False,
        **result,
    }
