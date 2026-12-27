from ..production import *
from .n017 import slug
from .v109 import SPEC as EVENT

SPEC = spec(
    "跨日业务时点审校",
    "按发生与获知两条时间线回放，遇异单引用、提前披露、重复冲突或逆向跳转时退回。",
    text("ticket", "业务号", "Q7"),
    grid("events", "事件记录", defaults(EVENT)["events"]),
    grid(
        "scenes",
        "镜头结论与截止时点",
        [
            dict(
                shot="S01", cut="2026-02-01T00:01:00+08:00", event_id="01", state="受理"
            ),
            dict(
                shot="S02", cut="2026-02-01T00:03:00+08:00", event_id="02", state="完成"
            ),
        ],
    ),
)


def run(ctx, d):
    ticket = slug(d["ticket"])
    terms = {}
    rows = []
    last = None
    for x in seq(d["events"], 500):
        k = slug(x["id"])
        need(terms.setdefault(k, x) == x, "事件编号冲突")
        need(iso(x["known"]) >= iso(x["event"]), "知情时点早于事件")
        slug(x["ticket"])
        slug(x["state"])
    for x in seq(d["scenes"]):
        sid = slug(x["shot"])
        cut = iso(x["cut"])
        need(last is None or cut >= last, "时间倒退，需明确拆分回顾章节")
        last = cut
        sel = terms.get(x["event_id"])
        need(sel and sel["ticket"] == ticket, f"{sid} 缺少同单回执")
        visible = [
            r
            for r in terms.values()
            if r["ticket"] == ticket and max(iso(r["event"]), iso(r["known"])) <= cut
        ]
        need(sel in visible, f"{sid} 提前披露")
        newest = max(iso(r["event"]) for r in visible)
        need(
            len({r["state"] for r in visible if iso(r["event"]) == newest}) == 1
            and iso(sel["event"]) == newest
            and sel["state"] == x["state"],
            f"{sid} 状态不符或事件冲突",
        )
        rows.append(
            dict(
                镜头=sid,
                可见事件数=len(visible),
                依据=sel["id"],
                结论=sel["state"],
                获知时间=sel["known"],
            )
        )
    dump(ctx, "known-as-of.json", rows)
    return result(f"{len(rows)} 镜按时点校核", rows, signature=fingerprint(d))
