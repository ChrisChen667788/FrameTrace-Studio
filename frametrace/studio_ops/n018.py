from ..production import *
from .n017 import inventory, previous, slug

SPEC = spec(
    "按指纹重连",
    "与同修订的收件清单比较。确认后生成可追溯的只读路径映射，原件留在操作者磁盘。",
    upload(
        "target", "替代资料包或文件", ".zip,.pdf,.md,.txt,.step,.stp,.mp4,.png,.glb"
    ),
    text("alias", "新介质别名", "工作盘"),
    toggle("apply", "仅接纳全部唯一匹配的映射"),
)


def run(ctx, d):
    a = previous(ctx, "n017")
    b = inventory(d["target"], d["target_name"])
    rows = []
    mapping = {}
    for old in a["records"]:
        eq = [
            i["key"]
            for i in b
            if old["sha256"]
            and old["sha256"] == i["sha256"]
            and old["mode"] not in ("隔离", "格式待核")
            and i["mode"] == old["mode"]
        ]
        if old["key"] in eq:
            eq = [old["key"]]
        state = (
            "匹配"
            if len(eq) == 1
            else "多处同件"
            if eq
            else "同名异件"
            if any(i["key"] == old["key"] for i in b)
            else "缺失或隔离"
        )
        if len(eq) == 1:
            mapping[old["key"]] = eq[0]
        rows.append(dict(原始=old["key"], 状态=state, 新路径="、".join(eq)))
    ok = len(mapping) == len(rows)
    need(not d["apply"] or ok, "存在不唯一、隔离或缺件项，不能接纳")
    data = dict(
        source=a["signature"],
        from_alias=a["alias"],
        to_alias=slug(d["alias"]),
        mapping=mapping,
        applied=d["apply"] and ok,
    )
    dump(ctx, "relink.json", data)
    dump(
        ctx,
        "restore.json",
        dict(
            source=a["signature"],
            alias=a["alias"],
            keys=[x["key"] for x in a["records"]],
        ),
    )
    return result(
        f"{len(mapping)} / {len(rows)} 唯一匹配 · "
        + ("已接纳" if data["applied"] else "预检"),
        rows,
        **data,
    )
