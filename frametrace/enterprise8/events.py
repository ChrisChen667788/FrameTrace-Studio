"""Project a complete, paged Ark history into redacted, round-aware observations."""

import re
from urllib.parse import unquote, urlsplit

from ..production import fingerprint, iso, need

URL = re.compile(r"""https://[^\s<>"'\]\)）]+""", re.IGNORECASE)
VIDEO = {".mp4", ".webm", ".mov", ".mkv", ".m4v"}


def identifiers(value):
    need(
        type(value) is str and re.fullmatch("[A-Za-z0-9_-]{1,160}", value),
        "无有效会话或事件号",
    )
    return value


def _text(content):
    if isinstance(content, str):
        yield content
    elif isinstance(content, list):
        for item in content:
            yield from _text(item)
    elif isinstance(content, dict):
        for key in ("text", "url", "file_url", "video_url"):
            if key in content:
                yield from _text(content[key])


def _links(content):
    links = set()
    for s in _text(content):
        for m in URL.finditer(s):
            try:
                url = urlsplit(m.group(0).rstrip(".,。，；"))
                if not url.hostname or url.username is not None:
                    continue
                name = unquote(url.path).split("/")[-1].casefold()
            except ValueError:
                continue
            ext = "." + name.rsplit(".", 1)[1] if "." in name else ""
            links.add("video" if ext in VIDEO else "reference" if ext else "unknown")
    return links


def project(events, session, anchors, origins=None):
    """No URL is an accepted artifact. Keep only its kind and the event digest.

    An unambiguous user-message timestamp delimits this round. Equal times and
    unanchored histories deliberately require inspection. An edited *old*
    event cannot enter a newer round by acquiring a signed URL.
    """
    seen = set()
    ordered = []
    for item in events:
        need(
            type(item) is dict and item.get("session_id", session) == session,
            "会话错配",
        )
        eid = identifiers(item.get("id"))
        digest = fingerprint(item)
        if (eid, digest) in seen:
            continue
        seen.add((eid, digest))
        need(
            type(item.get("processed_at")) is str and type(item.get("type")) is str,
            "事件格式错误",
        )
        ordered.append((iso(item["processed_at"]), eid, digest, item))
    ordered.sort(key=lambda x: x[0])
    users = {(ts, eid) for ts, eid, _, e in ordered if e["type"] == "user.message"}
    matched = {(ts, eid) for ts, eid in users if eid in anchors}
    start = next(iter(matched))[0] if len(matched) == 1 else None
    stop = min(
        (ts for ts, eid in users - matched if start and ts >= start), default=None
    )
    origin = {} if origins is None else origins
    for ts, eid, digest, item in ordered:
        kind = item["type"]
        first = origin[eid] = min(origin.get(eid, ts), ts)
        current = bool(start and first > start and (stop is None or ts < stop))
        round_state = "current" if current else "other" if start else "unconfirmed"
        if kind == "user.message":
            round_state = "anchor" if start and eid in anchors else "other"
        links = _links(item.get("content")) if kind == "agent.message" else set()
        failed = (
            kind == "session.status_idle"
            and isinstance(item.get("stop_reason"), dict)
            and item["stop_reason"].get("type") == "retries_exhausted"
        )
        candidate = current and "video" in links
        if round_state == "other":
            category = "非本轮"
        elif candidate:
            category = "有候选待核"
        elif "reference" in links:
            category = "参考资料"
        elif links:
            category = "链接待辨"
        elif failed:
            category = "错误待核"
        else:
            category = "进度"
        yield dict(
            eid=eid,
            digest=digest,
            category=category,
            scope=round_state,
            processed=ts.isoformat(),
            has_candidate=candidate,
            link=round_state != "other" and bool(links & {"video", "unknown"}),
            reference="reference" in links,
            failed=failed and current,
        )
