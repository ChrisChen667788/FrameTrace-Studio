from ..production import *

SPEC = spec(
    "工作断点与交接",
    "保存当前工程的看片位置、筛选和待办。可以在结果区返回原视图。",
    text("target", "镜头或零件参数", ""),
    num("offset", "镜内帧，从 0 开始", 0, 0, 1000000, step=1),
    text("filter", "工作筛选", "待复核"),
    text("todo", "下一步", "核实材料出处"),
)


def run(ctx, d):
    t = d["target"].strip()
    p = ctx.project
    start = 0
    if p.kind == "film":
        t = t or "S01"
        n = next((i for i, s in enumerate(p.shots) if s.id == t), None)
        need(n is not None and ctx.report, "请选取已生成影片中的镜头")
        row = ctx.report["shots"][n]
        need(0 <= d["offset"] < row["end_frame"] - row["start_frame"], "帧号越界")
        start = (row["start_frame"] + d["offset"]) / ctx.report["fps"]
    else:
        t = t or "thickness"
        need(t in p.params and not d["offset"], "请填写正确的参数名，零件不支持帧号")
    resume = dict(
        target=t,
        seconds=start,
        revision=ctx.v,
        todo=expect(d["todo"]),
        filter=d["filter"],
    )
    dump(ctx, "resume.json", resume)
    return dict(
        **result(
            "已保存工作断点 · " + t,
            [{"目标": t, "位置 s": round(start, 3), "任务": resume["todo"]}],
        ),
        resume=resume,
    )
