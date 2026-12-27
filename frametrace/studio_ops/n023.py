from ..production import *
from .n017 import previous, slug

SPEC = spec(
    "声明逐条裁决",
    "每条结论记录依据类型、裁决理由、受众和期限。教学假设只以示意呈现。复核人代号不代表身份认证。",
    text("reviewer", "复核人代号", ""),
    text("until", "有效至 YYYY-MM-DD", ""),
    grid(
        "decisions",
        "裁决表",
        [
            dict(
                claim=k,
                evidence="题设",
                use="示意",
                audience="内部",
                reason="仅供换热算例讲解",
            )
            for k in ["C01", "C02"]
        ],
    ),
)


def current(ctx):
    a = previous(ctx, "n021")
    b = previous(ctx, "n022")
    need(a["signature"] == b["source"], "来源变更，请先重做跨课通知")
    return a, b


def run(ctx, d):
    a, b = current(ctx)
    review = slug(d["reviewer"])
    try:
        end = date.fromisoformat(d["until"])
    except ValueError as err:
        raise ValueError("请填写复核有效日期") from err
    need(end >= date.today(), "复核已过期")
    decisions = {}
    rows = []
    for t in seq(d["decisions"]):
        k = slug(t["claim"])
        need(k in a["targets"] and k not in decisions, "无效或重复的声明")
        src, act, pub = t["evidence"], t["use"], t["audience"]
        need(
            src in ["现场记录", "批准图纸", "题设", "厂家说明", "同类参考", "有争议"]
            and act in ["实证", "示意", "保留"]
            and pub in ["内部", "公开"],
            "未识别声明分类",
        )
        need(
            act != "实证" or src in ["现场记录", "批准图纸"], "参考资料不能作为现场实证"
        )
        if act != "保留":
            need(
                len(a["targets"][k]["hits"]) == 1
                and src != "有争议"
                and not a["blank"],
                "争议、无文字页或定位不唯一，先保留",
            )
        decisions[k] = dict(
            evidence=src, use=act, audience=pub, reason=expect(t["reason"], 500)
        )
        rows.append(dict(声明=k, 结论=act, 范围=pub))
    required = {it["claim"] for it in b["bindings"].values()}
    need(required <= set(decisions), "有关联声明尚未复核")
    payload = dict(
        review=review, until=end.isoformat(), decisions=decisions, graph=b["signature"]
    )
    dump(ctx, "review.json", payload)
    return result(
        f"{len(rows)} 个裁决 · 有效至 {end}",
        rows,
        ["仅记录本地裁决，授权范围和镜头实物需独立核验。"],
        **payload,
    )
