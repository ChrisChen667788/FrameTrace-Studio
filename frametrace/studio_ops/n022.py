from ..production import *
from .n017 import previous, slug

SPEC = spec(
    "换源影响与跨课通知",
    "关联原文锚点和课程或镜头。即使摘录没有变化，原件换版后也必须再次复核。",
    grid(
        "bindings",
        "课程、镜头和结论",
        [
            {"course": "教学", "shot": "S03", "claim": "C02"},
            {"course": "复习", "shot": "S04", "claim": "C02"},
            {"course": "教学", "shot": "S01", "claim": "C01"},
        ],
    ),
)


def run(ctx, d):
    a = previous(ctx, "n021")
    old = ctx.latest("n022")
    past = old["data"] if old else None
    changed = bool(past and a["signature"] != past["source"])
    bindings = {}
    rows = []
    for item in seq(d["bindings"], 500):
        course, shot, key = (slug(item[k]) for k in ["course", "shot", "claim"])
        name = "/".join([course, shot, key])
        need(name not in bindings, "重复关联")
        hits = a["targets"].get(key, {}).get("hits", [])
        target = fingerprint(a["targets"][key]) if len(hits) == 1 else None
        status = (
            "锚点缺失或不唯一"
            if not target
            else "换源待核"
            if changed
            else "新关联"
            if not past or name not in past["bindings"]
            else "匹配"
        )
        bindings[name] = dict(course=course, shot=shot, claim=key, span=target)
        rows.append(dict(课程=course, 镜号=shot, 依据=key, 状态=status))
    removed = sorted(set(past["bindings"] if past else []) - set(bindings))
    payload = dict(
        source=a["signature"],
        bindings=bindings,
        removed=removed,
        signature=fingerprint([a["signature"], bindings]),
        affected=sorted({k.split("/")[0] for k in [*bindings, *removed]})
        if changed
        else [],
    )
    dump(ctx, "propagation.json", payload)
    return result(
        f"{len(bindings)} 个关联 · {len(removed)} 项移除",
        rows,
        ["旧复核结论失效，请重新裁决"] if changed else [],
        **payload,
    )
