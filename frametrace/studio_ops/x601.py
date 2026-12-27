"""Prepare an evidence request or record an independently signed decision."""

from ..production import spec, option, text, upload, dump, result, need
from ..readiness import GATES, record, make, report
from ..receipts import strict

CHOICES = {v[0]: k for k, v in GATES.items()}
SPEC = spec(
    "交付核验 · 外部签收",
    "先查看清单，按类别选择原件，生成请求供独立复核。签发人离线签名后，同一对原件连同签名回传。文件只保留指纹。",
    option("action", "操作", "查看清单", "签发请求", "登记回执"),
    text("build", "发行包 SHA-256"),
    option("gate", "验收类别", *CHOICES),
    option("decision", "结论", "通过", "退回"),
    upload("first", "第一份原件 · 对照清单", ".json,.csv,.pdf,.zip,.xlsx", False),
    upload("second", "第二份原件 · 对照清单", ".json,.csv,.pdf,.zip,.xlsx", False),
    upload("signature", "独立签名 · 登记时提供", ".json", False),
)


def run(ctx, d):
    kind = CHOICES[d["gate"]]
    action = d["action"]
    label = ""
    if action != "查看清单":
        req = make(ctx, kind, d["build"], d["decision"], d["first"], d["second"])
        if action == "签发请求":
            dump(ctx, "request.json", req)
            label = "已生成待签请求 · "
        else:
            need(d.get("signature"), "缺签名")
            label = (
                "已登记 · "
                if record(ctx, req, strict(d["signature"]))
                else "已有相同决定 · "
            )
    rows = report(ctx, d["build"])
    count = sum(x["通过"] for x in rows)
    dump(ctx, "review.json", dict(build=d["build"], entries=rows, public=False))
    return result(
        f"{label}独立回执 {count} / {len(rows)}",
        rows,
        ["每次放行复算有效期、撤权与依据。文档真实性和授权范围由签发人承担。"],
        build=d["build"],
        count=count,
        public=False,
    )
