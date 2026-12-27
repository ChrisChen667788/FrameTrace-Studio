"""Route a shot using quotes and the operator's actual account entitlements."""

from ..production import (
    spec,
    grid,
    text,
    num,
    option,
    need,
    seq,
    expect,
    dump,
    result,
    fingerprint,
)
from .v500 import positive, code

ROUTES = {
    "静帧": ("Codex Image", "GPT Image", "Seedream", "MiniMax 图像", "本地"),
    "配景": ("Tripo", "Blender", "本地"),
    "环境": ("Seedance", "Blender", "本地"),
    "配音": ("MOSS", "即梦", "MiniMax 语音", "本地"),
    "工程": ("Blender", "本地"),
}
SPEC = spec(
    "按镜头选材与预算",
    "这里按历史记录试算渠道。要评选同场景实图，请打开「制作管线 → 三家同题」。配景指三维资产。",
    text("shot", "镜头号", "S01"),
    option("task", "环节", *ROUTES),
    option("director", "编排记录", "Codex", "Claude", "人工"),
    option("scope", "材料范围", "仅本机", "允许脱敏外发"),
    num("cap", "预算分", 100, 0, 10**8, step=1),
    grid(
        "routes",
        "渠道记录 · score 是团队同题评分",
        [
            dict(
                provider="本地",
                version="1",
                access="复用",
                license="示例",
                export=True,
                cents=0,
                attempts=1,
                passed=1,
                minutes=8,
                score=80,
            )
        ],
    ),
)


def run(ctx, d):
    rows = []
    rank = []
    shot = code(d["shot"])
    cap = positive(d["cap"], 10**8, 0)
    for i, r in enumerate(seq(d["routes"], 30)):
        name = expect(r.get("provider"))
        ver = expect(r.get("version"))
        mode = expect(r.get("access"))
        need(mode in ("复用", "本机", "API", "交互", "导入"), "访问方式错误")
        cost = positive(r.get("cents"), lo=0)
        n = positive(r.get("attempts"), lo=0)
        ok = positive(r.get("passed"), n, 0)
        minutes = positive(r.get("minutes"), lo=0)
        score = positive(r.get("score"), 100, 0)
        reason = []
        if name not in ROUTES[d["task"]]:
            reason.append("能力不符")
        if mode == "本机" and name not in ("本地", "Blender", "MOSS"):
            reason.append("部署待核")
        if mode in ("API", "交互") and d["scope"] != "允许脱敏外发":
            reason.append("禁止外发")
        if d["task"] == "工程" and mode in ("API", "交互"):
            reason.append("工程件保留本机")
        if not str(r.get("license") or "").strip() or r.get("export") is not True:
            reason.append("许可或导出待核")
        if cost > cap:
            reason.append("超预算")
        rate = ok / n if n else 0
        if not reason:
            rank.append((-rate, -score, cost, minutes, i))
        rows.append(
            dict(
                渠道=name,
                版本=ver,
                方式=mode,
                记录=f"{ok}/{n}",
                预占分=cost,
                人工分钟=minutes,
                结论="、".join(reason) or "可候选",
            )
        )
    pick = rows[min(rank)[4]] if rank else None
    dump(
        ctx,
        "route.json",
        dict(
            shot=shot,
            task=d["task"],
            director=d["director"],
            scope=d["scope"],
            routes=d["routes"],
            decisions=rows,
            pick=pick,
        ),
    )
    return result(
        "历史记录推荐 " + pick["渠道"] if pick else "无可用渠道，保留原稿",
        rows,
        ["仅按登记数据评估，不验证外部账户，不自动调用。"],
        pick=pick,
        digest=fingerprint(d),
        sent=False,
    )
