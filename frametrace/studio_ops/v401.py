from .v400 import spec, field, require, number, report, source, dump, checked
from .. import media
from tempfile import TemporaryDirectory
from pathlib import Path
import shutil

SPEC = spec(
    "限时整课母片",
    "以本版已生成有声课为准，按镜头时长比例增加停留。不会加速或截断。输出为独立定时审片。",
    field("seconds", "目标总秒数", 60, "number", min=3, max=600, step=1),
)


def allocate(base, goal):
    require(
        base and all(type(x) == int and 72 <= x <= 1440 for x in base),
        "镜内时间超出范围",
    )
    more = goal - sum(base)
    require(
        0 <= more and goal <= 1440 * len(base),
        f"目标需在 {sum(base)} 至 {1440 * len(base)} 帧之间，不能压缩原声",
    )
    result = base[:]
    for _ in range(more):
        i = min(
            (i for i, n in enumerate(result) if n < 1440),
            key=lambda k: result[k] / base[k],
        )
        result[i] += 1
    return result


def inputs(ctx):
    p = ctx.project.model_dump()
    for s in p["shots"]:
        if s["asset"]:
            path = ctx.root / "assets" / s["asset"]
            s["background"] = str(checked(path, s["asset"].split(".")[0]).absolute())
    return p


def run(ctx, d):
    r = report(ctx)
    goal = number(d["seconds"], 3, 600) * 24
    require(r["audio"] and ctx.project.voice, "本操作要求有声原片")
    source(ctx)
    base = [s["frames"] for s in r["shots"]]
    plan = allocate(base, goal)
    p = inputs(ctx)
    for s, n in zip(p["shots"], plan, strict=True):
        s["window"] = n
    with TemporaryDirectory() as folder:
        temp = Path(folder)
        dest = temp / "master"
        m = media.render(p, dest, temp / "cache")
        require(
            m["audio"]
            and m["frames"] == goal
            and m["master"]["samples"] == 2000 * goal,
            "本机语音或时间轴不满足交付要求",
        )
        for file in [
            "movie.mp4",
            "quality.json",
            "captions.vtt",
            "chapters.vtt",
            "narration.wav",
            "contact.jpg",
        ]:
            shutil.copyfile(dest / file, ctx.out / file)
    for s in p["shots"]:
        s.pop("background", None)
    dump(ctx, "timed-project.json", p)
    return dict(
        summary=f"{goal // 24} 秒 · {goal} 帧 · {goal * 2000} 样点",
        warnings=m["warnings"],
        rows=[
            {
                "镜头": s["id"],
                "原时长帧": old,
                "新时长帧": n,
                "新增停留帧": n - old,
                "插片末帧延展": s["insert_hold_frames"],
            }
            for s, old, n in zip(m["shots"], base, plan)
        ],
        data={"frames": goal, "samples": goal * 2000, "sha256": m["sha256"]},
    )
