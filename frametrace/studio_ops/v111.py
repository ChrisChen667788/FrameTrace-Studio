from ..production import *

SPEC = spec(
    "教学脚本编排",
    "将问题、观察动作与结论按可用时长编排。引用应可供讲师追查。",
    text("target", "本课目标", "识别工位转向"),
    num("seconds", "总时窗 s", 30, 3, 7200),
    grid(
        "outline",
        "问题、演示及验证",
        [
            dict(
                phase="问题",
                ref="讲义 P1",
                line="该从哪一面判断方向？",
                action="固定正视图",
                seconds=6,
            ),
            dict(
                phase="演示",
                ref="讲义 P2",
                line="观察高亮工位旋转。",
                action="播放转盘",
                seconds=8,
            ),
            dict(
                phase="验证",
                ref="讲义 P3",
                line="按相同观察方向判断。",
                action="暂停提问",
                seconds=5,
            ),
        ],
    ),
)


def run(ctx, d):
    target = expect(d["target"])
    lst = seq(d["outline"], 24)
    phase = [x["phase"] for x in lst]
    need(
        phase[0] == "问题" and phase[-1] == "验证" and "演示" in phase[1:-1],
        "教学须包含问题、演示和验证",
    )
    t = 0
    rows = []
    s = "# " + target + "\n"
    for x in lst:
        u = t + real(x["seconds"], 1, 600)
        ref, body, act = [expect(x[k]) for k in ["ref", "line", "action"]]
        rows.append(
            {
                "开始 s": t,
                "结束 s": u,
                "阶段": x["phase"],
                "内容": body,
                "动作": act,
                "引用": ref,
            }
        )
        s += f"\n## {t:g}–{u:g} s · {act}\n\n{body}\n\n> {ref}\n"
        t = u
    need(t <= d["seconds"], "教学安排超出总时窗")
    (ctx.out / "lesson.md").write_text(s)
    return result(f"{len(rows)} 镜 · 使用 {t:g} 秒", rows, seconds=t)
