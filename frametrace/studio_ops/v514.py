"""Session-only, local preview. Only an allowlisted observation is archived."""

from ..production import spec, grid, result, seq, need, real

SPEC = spec(
    "只读窗口参考",
    "请仅共享有权查看的单个应用窗口。失焦或结束立即停流，归档仅含结束原因和时长。",
    grid("events", "已结束的临时参考", []),
)


def run(ctx, d):
    rows = []
    for e in seq(d["events"]):
        need(
            isinstance(e, dict)
            and set(e) == {"surface", "consent", "reason", "ms"}
            and e["surface"] == "window"
            and e["consent"] is True
            and e["reason"] in ("手动结束", "失焦", "共享结束", "超时"),
            "只接受明确授权、已结束且不含画面和窗口标题的单窗口记录",
        )
        rows.append(
            {
                "类型": "临时窗口",
                "时长 ms": round(real(e["ms"], 0, 86400000), 2),
                "结束状态": e["reason"],
            }
        )
    return result(
        f"{len(rows)} 次已结束的单窗口观察",
        rows=rows,
        warnings=["浏览器事件不构成外部软件操作授权。"],
        count=len(rows),
        retained_pixels=False,
    )
