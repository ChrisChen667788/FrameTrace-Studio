from ..production import *

SPEC = spec(
    "跨日回执重放",
    "业务发生与系统获知分别截止，所有时间需带偏移。仅用脱敏或教学记录。",
    text("ticket", "单据", "Q7"),
    text("event", "业务截止", "2026-01-31T23:59:50+08:00"),
    text("known", "已知截止", "2026-02-01T00:01:00+08:00"),
    grid(
        "events",
        "状态事件",
        [
            dict(
                id="01",
                ticket="Q7",
                event="2026-01-31T23:58:00+08:00",
                known="2026-01-31T23:59:00+08:00",
                state="受理",
            ),
            dict(
                id="02",
                ticket="Q7",
                event="2026-01-31T23:59:30+08:00",
                known="2026-02-01T00:02:00+08:00",
                state="完成",
            ),
        ],
    ),
)


def run(ctx, d):
    t, k = iso(d["event"]), iso(d["known"])
    seen = {}
    rows = []
    for r in seq(d["events"]):
        if r["ticket"] != expect(d["ticket"]):
            continue
        a, b = iso(r["event"]), iso(r["known"])
        if a > t or b > k:
            continue
        key = expect(r["id"])
        need(b >= a, "获知时间早于发生时间")
        need(seen.setdefault(key, r) == r, "同号事件冲突")
    for r in sorted(
        seen.values(), key=lambda x: (iso(x["event"]), iso(x["known"]), x["id"])
    ):
        rows.append(
            {
                "事件": r["id"],
                "发生": r["event"],
                "获知": r["known"],
                "状态": expect(r["state"]),
            }
        )
    state = rows[-1]["状态"] if rows else "待核实"
    dump(ctx, "visible.json", rows)
    return result("截至所选时点 · " + state, rows, state=state)
