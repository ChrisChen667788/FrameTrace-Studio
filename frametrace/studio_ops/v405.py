from .v400 import spec, field, require, clean, dump
from collections import Counter
from .v402 import manifest
from .v403 import expiry

SPEC = spec(
    "录音批次对账",
    "全量模式须一一对应。补丁模式允许缺句，换主讲后须整批复核。",
    field("mode", "覆盖范围", "全量", "select", options=["全量", "补丁"]),
    field("actor", "本轮主讲", "主讲甲"),
    field(
        "rows",
        "录音登记表",
        [],
        "json",
        help="先留空取得清单，补齐 actor、until 和 sha256 后再导入。",
    ),
)
import re


def run(ctx, d):
    actor = clean(d["actor"])
    items = d["rows"]
    require(
        d["mode"] in ["全量", "补丁"] and isinstance(items, list) and len(items) <= 500,
        "请检查模式及清单格式",
    )
    base = manifest(ctx)
    refs = {s["id"]: s["key"] for s in base}
    for x in items:
        require(
            isinstance(x, dict) and isinstance(x.get("id"), str) and x["id"] in refs,
            "含有未知句号",
        )
    counts = Counter(x["id"] for x in items)
    index = {x["id"]: x for x in items}
    changed = any(x.get("actor") != actor for x in items)
    rows = []
    template = []
    for uid, key in refs.items():
        template.append(dict(id=uid, key=key, actor=actor, until="", sha256=""))
        reasons = []
        if uid not in counts:
            if d["mode"] == "全量" or changed:
                reasons.append("缺录音")
        else:
            x = index[uid]
            if counts[uid] > 1:
                reasons.append("重号")
            if x.get("key") != key:
                reasons.append("过版")
            if not re.fullmatch("[a-f0-9]{64}", str(x.get("sha256"))):
                reasons.append("无音频摘要")
            try:
                expiry(x.get("until"))
            except ValueError:
                reasons.append("期限无效")
        if changed:
            reasons.append("主讲变化，全批复核")
        rows.append(
            {
                "句号": uid,
                "状态": "、".join(reasons) or ("登记相符" if uid in index else "沿用"),
            }
        )
    dump(ctx, "batch-template.json", template)
    blocked = not items or any(x["状态"] not in ("沿用", "登记相符") for x in rows)
    return dict(
        summary="批次待核" if blocked else "登记表匹配 · 仍需听审",
        rows=rows,
        data={"blocked": blocked},
        warnings=["只比对登记字段。未检查本机清单外的音频实体。"],
    )
