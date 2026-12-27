from ..production import *
from ..projects import Project
from .v103 import audit

SPEC = spec(
    "分众课程派生",
    "以原文证据创建独立可改的教学草稿。只提取指定镜的文字，不带原音和插片。",
    text("audience", "适用受众", "维护班"),
    text("shots", "原片镜号，逗号分隔", "S01,S02"),
    toggle("allow", "已核对原文授权、上下文与摘录范围"),
    kind="film",
)


def run(ctx, d):
    audience = expect(d["audience"], 10)
    ids = [x.strip() for x in d["shots"].replace("，", ",").split(",")]
    need(d["allow"] and len(set(ids)) == len(ids), "须确认摘录权利且镜号不能重复")
    with ctx.store.tx() as db:
        rows, _ = audit(ctx, db, [])
    need(all(r["状态"] == "允许展示" for r in rows), "项目存在受限材料")
    shots = []
    for i, sid in enumerate(ids, 1):
        old = next((s for s in ctx.project.shots if s.id == sid), None)
        need(old is not None, "找不到镜头 " + sid)
        shots.append(
            old.model_copy(
                update=dict(
                    asset="",
                    in_frame=0,
                    id=f"S{i:02}",
                    origin=f"{ctx.pid}:R{ctx.v}:{sid}",
                )
            )
        )
    new = Project(
        kind="film",
        title=(audience + " · " + ctx.project.title)[:18],
        shots=shots,
        voice=ctx.project.voice,
    )
    pid = ctx.store.create(new)
    return dict(
        **result(
            f"已创建 {len(shots)} 镜摘编稿",
            [{"镜号": s.id, "原镜": s.origin, "出处": s.source} for s in shots],
            ["仅作草稿，引用原结论前需复查被删减的条件"],
        ),
        project_id=pid,
    )
