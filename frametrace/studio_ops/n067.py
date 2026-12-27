from .n066 import *

CHECKS = ["原文单位", "术语听审", "动作遮挡", "素材许可", "字幕同步"]
SPEC = spec(
    "双人签审记录",
    "本机留存人工声明，逐项勾选并绑定片源。只用于内部流转，不提供身份认证及公开发布。",
    text("editor", "制作人"),
    text("reviewer", "审核人"),
    text("receipt", "审片记录编号"),
    *(toggle(f"c{i}", label) for i, label in enumerate(CHECKS)),
    kind="film",
)


def approve(qa, issues, d):
    a, b = expect(d["editor"], 60), expect(d["reviewer"], 60)
    need(a.casefold() != b.casefold(), "制审须分离")
    need(
        issues["qa"] == fingerprint(qa) and not (qa["issues"] or issues["issues"]),
        "存在问题或质检已过期",
    )
    need(all(d[f"c{i}"] is True for i in range(len(CHECKS))), "请完成全部复核")
    if qa["until"]:
        expiry(qa["until"])
    return dict(
        editor=a,
        reviewer=b,
        receipt=expect(d["receipt"], 80),
        master=qa["sha256"],
        review=fingerprint(issues),
        scope="内部审片",
        issued=datetime.now(timezone.utc).isoformat(),
        until=qa["until"],
    )


def run(ctx, d):
    qa, p, s = target(ctx)
    if qa["mode"] == "曲线合成":
        need(
            latest(ctx, "x403")["source"] == ctx.last("x401")["rid"], "须先冷验本次合成"
        )
        need(not latest(ctx, "x401")["independent"], "静音样卡不可签审")
    if qa["mode"] == "最新合版":
        need(latest(ctx, "n064")["verified"] == qa["sha256"], "请先核对冷构建")
    doc = approve(qa, latest(ctx, "n066"), d)
    dump(ctx, "attestation.json", doc)
    return result("已记录制审双方声明", warnings=["本机记录无法验证签署人身份"], **doc)
