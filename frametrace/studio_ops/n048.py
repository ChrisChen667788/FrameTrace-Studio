from .n047 import *
from zipfile import ZipFile, ZIP_DEFLATED

SPEC = spec(
    "草剪分章与无损回读",
    "将时间线打包为逐章决定表。章节只保留所引资料，分段区间不伪装成重新配过音的分镜。",
    option("input", "时间线", "最新编辑", "原草剪"),
    toggle("consent", "已核对导出资料的内部使用许可"),
    kind="film",
)


def chapter(doc, n):
    cuts = [c for c in doc["cuts"] if c["chapter"] == n]
    need(cuts, "不存在此章")
    idx = {a: {} for a in ["claims", "objects", "voices"]}
    for c in cuts:
        for k, ids in [
            ("claims", [c["claim"]]),
            ("objects", [c["object"]]),
            ("voices", c["voices"]),
        ]:
            for id in ids:
                idx[k][id] = doc[k][id]
    return dict(cuts=cuts, **idx)


def verify(doc, parts):
    merged = []
    for i, p in enumerate(parts, 1):
        need(p == chapter(doc, i), "章节、顺序或引用不一致")
        merged += p["cuts"]
    need(doc["cuts"] == merged, "章节数量有误")
    return len(parts)


def run(ctx, d):
    need(d["consent"] is True, "需核对资料范围")
    doc = current(ctx, d["input"])
    z = ctx.out / "timeline.zip"
    with ZipFile(z, "w", ZIP_DEFLATED) as a:
        for n in range(1, doc["cuts"][-1]["chapter"] + 1):
            a.writestr(f"chapter-{n:03}.json", compact(chapter(doc, n)))
        a.writestr(
            "index.json",
            compact(
                {
                    k: v
                    for k, v in doc.items()
                    if k not in ("cuts", "objects", "voices", "claims")
                }
            ),
        )
    with ZipFile(z) as a:
        n = verify(
            doc,
            [json.loads(a.read(p)) for p in a.namelist() if p.startswith("chapter-")],
        )
    return result(
        f"{n} 章 · {len(doc['cuts'])} 个引用点均已回读",
        warnings=["仅为内部剪辑决定表，媒体和制作依赖未打入。"],
        timeline=fingerprint(doc),
        sha256=digest(z),
    )
