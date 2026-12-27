from ..production import *

SPEC = spec(
    "改稿依赖扩散",
    "为镜内和整课交付物推演影响，实际命中以构建报告为准。",
    text("shot", "原镜号", "S01"),
    option("edit", "改动类型", "术语", "画面", "原文", "字幕", "旁白", "时长"),
    toggle("lock", "保持已审声音不变"),
    kind="film",
)


def run(ctx, d):
    need(d["shot"] in [x.id for x in ctx.project.shots], "镜号不存在")
    graph = {
        "术语": ["旁白"],
        "原文": ["题册", "引文", "画面", "旁白"],
        "旁白": ["字幕", "声轨", "时长"],
        "时长": ["章节", "画面", "切点"],
        "画面": ["成片", "接触表"],
        "字幕": ["字幕文件", "成片"],
        "声轨": ["成片", "母带"],
        "成片": ["复课包"],
        "题册": ["复课包"],
    }
    nodes = [d["edit"]]
    rows = []
    for node in nodes:
        for dest in graph.get(node, []):
            if dest not in nodes:
                nodes.append(dest)
            rows.append({"上游": node, "重查": dest})
    locked = d["lock"] and "声轨" in nodes
    return result(
        f"影响 {len(nodes) - 1} 类交付物",
        rows,
        ["与已审声轨锁冲突"] if locked else [],
        locked=locked,
        targets=nodes,
    )
