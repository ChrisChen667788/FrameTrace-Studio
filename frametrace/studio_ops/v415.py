from .v400 import spec, field, require, number, dump

SPEC = spec(
    "主附片时间换算",
    "主片与附片均按 24 fps。事件使用主片帧号。连续播放跨入点时只插一次，跳转不插。",
    field("total", "主片总帧数", 43200, "number", min=2, max=864000, step=1),
    field("at", "主片插入帧", 37830, "number", min=1, max=863999, step=1),
    field("length", "附片帧数", 720, "number", min=1, max=43200, step=1),
    field("available", "附片可用", True, "bool"),
    field(
        "events",
        "主片事件序列",
        [["播放", 37829], ["播放", 37830], ["跳转", 37800], ["播放", 37900]],
        "json",
    ),
)


def run(ctx, d):
    total = number(d["total"], 2, 864000)
    point = number(d["at"], 1, total - 1)
    n = number(d["length"], 1, 43200)
    available = d["available"]
    events = d["events"]
    require(
        type(available) == bool and isinstance(events, list) and 0 < len(events) <= 200,
        "请检查事件列表",
    )
    prev = 0
    used = False
    rows = []
    for e in events:
        require(
            isinstance(e, list) and len(e) == 2 and e[0] in ("播放", "跳转"),
            "事件须包含播放或跳转和目标帧",
        )
        action, to = e[0], number(e[1], 0, total - 1)
        require(action == "跳转" or to >= prev, "后退须使用跳转事件")
        insert = not used and available and action == "播放" and prev < point <= to
        used = used or insert
        rows.append(
            {
                "事件": action,
                "主片帧": to,
                "插入帧数": n if insert else 0,
                "顺播映射帧": to + (n if available and to >= point else 0),
            }
        )
        prev = to
    tracks = dict(
        main=total,
        insert=point,
        extra=n,
        total=total + (n if available else 0),
        played=used,
    )
    dump(ctx, "timeline.json", dict(tracks=tracks, events=rows))
    return dict(
        summary=f"连续全程 {tracks['total']} 帧 · 本次插播 {int(used)} 次",
        rows=rows,
        data=tracks,
        warnings=[] if available else ["附片不可用，仅保留主片，整包不合格"],
    )
