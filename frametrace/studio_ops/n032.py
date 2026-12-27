from ..production import *

from .n017 import previous, slug

SPEC = spec(
    "签认尺寸与修订绑定",
    "签认后可传入特征树。此处记录本地责任人声明，不能替代认证电子签章。",
    text("reviewer", "复核人代号", "reviewer-B"),
    text("sheet", "图号", "FT101"),
    text("rev", "版次", "A"),
    toggle("accept", "已复核原图、单位、投影与全部公差，同意生成展示实体"),
)


def chain(ctx):
    a, b, c = [previous(ctx, "n0" + str(i)) for i in (29, 30, 31)]
    need(a["id"] == b["sheet"] and b["id"] == c["candidate"], "上游已变化，重新双录")
    for record in (a, b, c):
        need(
            record["id"] == fingerprint({k: v for k, v in record.items() if k != "id"}),
            "图纸记录摘要不一致，请重新复核",
        )
    need(
        "fields" in b and "fields" in c and b["fields"].keys() == c["fields"].keys(),
        "缺少逐字段复核，请重新双录",
    )
    return a, b, c


def run(ctx, d):
    a, b, c = chain(ctx)
    reviewer = slug(d["reviewer"])
    need(reviewer.casefold() != c["operator"].casefold(), "需另一位复核人")
    need(
        c["state"] == "review"
        and not b["issues"]
        and all(a["meta"][k] == d[k] for k in ("sheet", "rev")),
        "存在冲突或版本不一致",
    )
    out = dict(
        review=c["id"],
        reviewer=reviewer,
        raw=a["raw"],
        meta=a["meta"],
        approved=d["accept"] is True,
    )
    fields = {}
    for name, origin in b["fields"].items():
        review = c["fields"][name]
        need(
            review["origin"] == origin["id"] and not review["difference"],
            "字段来源已变化或存在差异",
        )
        record = dict(
            field=name,
            raw=a["raw"],
            sheet=a["id"],
            candidate=b["id"],
            review=c["id"],
            origin=origin["id"],
            field_review=review["id"],
            extractor=origin["extractor"],
            engine=origin["engine"],
            anchors=origin["anchors"],
            reason=review["reason"],
            reason_scope=review["reason_scope"],
            operator=review["operator"],
            reviewer=reviewer,
            approved=out["approved"],
            identity="local-declaration",
        )
        if out["approved"]:
            record.update(value=origin["value"], tolerance=origin["tolerance"])
        record["signature"] = fingerprint(record)
        fields[name] = record
    out["fields"] = fields
    if out["approved"]:
        out.update(params=b["params"], tolerance=b["tolerance"])
        dump(ctx, "dimensions.json", b["params"])
    out["id"] = fingerprint(out)
    dump(ctx, "decision.json", out)
    return result("已签认尺寸" if out["approved"] else "等待签认 · 未释放尺寸", **out)
