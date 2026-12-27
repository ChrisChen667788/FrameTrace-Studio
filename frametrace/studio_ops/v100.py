from ..production import *

SPEC = spec(
    "任务委托书",
    "在项目下单独起草，未收到图纸或讲义也可保存。",
    text("audience", "使用人", "设备维护人员"),
    area("goal", "需要回答的问题", "如何核对关键尺寸并定位原始证据？"),
    option("scope", "范围", "内部", "待授权", "脱敏交付"),
    area("outputs", "逐行列出交付物", "尺寸核对表\n审阅版"),
    text("ref", "委托编号", "FT-001"),
)


def run(ctx, d):
    audience, goal, ref = expect(d["audience"]), expect(d["goal"]), expect(d["ref"])
    items = seq([i.strip() for i in d["outputs"].splitlines() if i.strip()], 25)
    need(len(set(items)) == len(items), "请合并重复的交付项")
    body = (
        f"# {ref} · {ctx.project.title}\n\nR{ctx.v}　{d['scope']}　{audience}\n\n{goal}\n\n"
        + "\n".join("- [ ] " + i for i in items)
    )
    (ctx.out / "brief.md").write_text(body)
    return result(
        f"已拟定 {len(items)} 项交付物",
        [{"序号": i, "交付物": x, "状态": "待核"} for i, x in enumerate(items, 1)],
        brief=d,
    )
