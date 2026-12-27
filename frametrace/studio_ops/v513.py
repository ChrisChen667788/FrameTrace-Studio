"""Statistics for local speech cancellation dispatch, not acoustic latency."""

from ..production import spec, grid, result, seq, need, real, dump
import math

SPEC = spec(
    "插话中止与统计",
    "主动开始本机播报，可手动打断或临时启用声强触发。仅测触发到调用取消的浏览器间隔。",
    grid("events", "本轮取消事件", []),
)


def run(ctx, d):
    items = seq(d["events"])
    waits = []
    seen = set()
    rows = []
    for e in items:
        need(
            isinstance(e, dict)
            and set(e) == {"seq", "cause", "ms"}
            and type(e["seq"]) == int
            and 0 < e["seq"] <= 1000000
            and e["seq"] not in seen
            and e["cause"] in ("手动", "声强"),
            "事件缺少有效序号、重复或含未支持字段",
        )
        seen.add(e["seq"])
        value = real(e["ms"], 0, 60000)
        waits.append(value)
        rows.append(
            {"播报号": e["seq"], "触发": e["cause"], "取消派发 ms": round(value, 3)}
        )
    waits.sort()

    def p(x):
        return round(waits[math.ceil(x * len(waits)) - 1], 3)

    data = dict(
        count=len(items),
        manual=sum(e["cause"] == "手动" for e in items),
        p50=p(0.5),
        p95=p(0.95),
        peak=p(1),
    )
    dump(ctx, "interrupts.json", dict(events=items, metrics=data))
    return result(
        f"{len(items)} 次中断 · 取消派发 P95 {p(0.95)} ms",
        rows=rows,
        warnings=[
            "浏览器事件记录只衡量取消请求，不含拾音、识别、实际停止放声或系统扬声器延迟。"
        ]
        + (["样本不足 20 条，分位数仅作联调观察。"] if len(items) < 20 else []),
        **data,
    )
