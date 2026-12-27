from ..production import *
from .n017 import slug

SPEC = spec(
    "工作环境迁移校验",
    "封存当前工程数据摘要及自选视图。迁移后提交快照，核对项目、相机、筛选、焦点和依赖。",
    upload("manifest", "复核已封存的快照（留空创建）", ".json", False),
    text("focus", "当前对象代号", "Body"),
    text("filter", "筛选表达式", ""),
    grid(
        "camera",
        "机位与朝向（同一坐标系）",
        {"eye": [140, -200, 70], "at": [0, 0, 0], "focal": 50},
    ),
    num("frame", "播放帧", 0, 0, 1000000, step=1),
)


def run(ctx, d):
    project = fingerprint(ctx.project.model_dump(mode="json"))
    required = {}
    for op in ["n017", "n018", "n019"]:
        r = ctx.latest(op)
        if r:
            required[op] = fingerprint(r["data"])
    if d["manifest"]:
        doc = json.loads(d["manifest"])
        h = doc.pop("integrity")
        need(
            fingerprint(doc) == h
            and doc["schema"] == "scene-state/1"
            and doc["project"] == project,
            "快照损坏、格式不符或工程内容有变",
        )
        need(required == doc["required"], "收件、重连或代理结果已变化，请重新核对")
        state = doc["state"]
    else:
        state = {k: d[k] for k in ["focus", "filter", "camera", "frame"]}
    cam = state["camera"]
    for k in ["eye", "at"]:
        need(len(seq(cam[k], 3)) == 3, "位置需三轴")
        for x in cam[k]:
            real(x)
    need(math.dist(cam["eye"], cam["at"]) > 1e-6, "相机与目标重合")
    real(cam["focal"], 1, 2000)
    slug(state["focus"])
    need(
        type(state["frame"]) == int
        and 0 <= state["frame"] <= 1000000
        and isinstance(state["filter"], str)
        and len(state["filter"]) < 500,
        "帧号或筛选条件无效",
    )
    snap = dict(schema="scene-state/1", project=project, required=required, state=state)
    snap["integrity"] = fingerprint(snap)
    dump(ctx, "scene-state.json", snap)
    return result(
        "迁移比对一致" if d["manifest"] else "已保存视图快照",
        [dict(字段=k, 值=compact(v)) for k, v in state.items()],
        ["仅恢复参数清单，系统权限与原始素材需单独重连。"],
        **snap,
    )
