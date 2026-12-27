from ..production import *
from .v510 import route, TERMS

SPEC = spec(
    "导航误差复盘",
    "只存命令指纹与原因，可剔除客户原话。批量检查跨项目、复合请求和导航失败。",
    grid(
        "cases",
        "预期工具或 STOP、ASK、MISS",
        [
            dict(prompt="识别图纸标注尺寸", kind="cad", target="v201"),
            dict(prompt="先看表盘，接着做爆炸图", kind="cad", target="ASK"),
        ],
    ),
)


def run(ctx, d):
    rows = []
    seen = set()
    for item in seq(d["cases"], 1000):
        q = expect(item["prompt"])
        k = item["kind"]
        target = item["target"]
        need(
            k in ("cad", "film") and target in [*TERMS, "STOP", "ASK", "MISS"],
            "未知任务目标",
        )
        h = fingerprint([q, k])
        need(h not in seen, "重复指令")
        seen.add(h)
        ids, m = route(q, k)
        hit = (
            ids[0]
            if m == "待确认"
            else "STOP"
            if m == "已取消"
            else "ASK"
            if len(ids) > 1 or m.startswith("含多个动作")
            else "MISS"
        )
        rows.append(
            {
                "指纹": h[:12],
                "类型": k,
                "目标": target,
                "实际": hit,
                "处理": m,
                "错误建议": hit != target and hit in TERMS,
            }
        )
    n = sum(x["目标"] == x["实际"] for x in rows)
    dump(ctx, "routes.json", rows)
    return result(
        f"{n}/{len(rows)} 命中 · 错误单项 {sum(r['错误建议'] for r in rows)}",
        rows,
        hits=n,
    )
