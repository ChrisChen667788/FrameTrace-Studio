from ..production import *
from .n027 import run as replay, SPEC as HISTORY
from datetime import timedelta
from zoneinfo import ZoneInfo

SPEC = spec(
    "业务日与双时点回放",
    "按同单可见事件切分讲师答案和学员练习。时区为上海，节假日和调休日由课程方提供。",
    *HISTORY["fields"],
    num("cutoff", "日切整点", 0, 0, 23, step=1),
    grid("closed", "另行休息日", []),
    grid("opened", "周末调班日", []),
    option("role", "教材版本", "学员", "讲师"),
)


def run(ctx, d):
    r = replay(ctx, d)
    closed, opened = (
        {date.fromisoformat(i) for i in d[k]} for k in ["closed", "opened"]
    )
    need(not closed & opened, "同一天不能同时营业和休息")
    rows = []
    for c, ev in zip(d["scenes"], r["rows"]):
        stamp = datetime.fromisoformat(c["cut"]).astimezone(ZoneInfo("Asia/Shanghai"))
        day = (stamp - timedelta(hours=d["cutoff"])).date()
        for _ in range(367):
            if day in opened or (day.weekday() < 5 and day not in closed):
                break
            day -= timedelta(days=1)
        else:
            raise ValueError("日历缺失")
        item = dict(
            镜号=c["shot"],
            业务日=day.isoformat(),
            时点=stamp.isoformat(),
            题目="该单当前可确认的最新状态是什么？",
        )
        if d["role"] == "讲师":
            item.update(答案=ev["结论"], 依据=ev["依据"])
        rows.append(item)
    (ctx.out / "known-as-of.json").unlink()
    dump(ctx, "exercise.json", rows)
    return result(
        f"{len(rows)} 镜 · {d['role']}版",
        rows,
        signature=fingerprint(
            [d["events"], d["scenes"], d["closed"], d["opened"], d["cutoff"]]
        ),
    )
