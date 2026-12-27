"""Route authorization manifest. No external transport is reachable."""

from ..production import spec, text, grid, result, dump, need, seq, expect
from ..enterprise8.meter import prepare
from .v102 import permission
from .v500 import transaction
import re

SPEC = spec(
    "委托范围与外发核对",
    "核对 meter 委托，金额来自项目原单。此处不发送。即使已有展示权，非文字材料仍须单独核准渠道。",
    text("order", "预占号", "ARK-001"),
    text("authorization", "文字外发授权编号"),
    text("title", "脱敏标题"),
    text("prompt", "将发送的完整文字"),
    grid("materials", "附加材料清单 · 类型、摘要及授权号，可留空", []),
)


def run(ctx, d):
    preview = prepare(ctx.store, ctx.pid, ctx.v, d)
    rows = [
        dict(
            类型="文字",
            材料=preview["digest"][:16],
            许可=preview["authorization"],
            结论="只可由独立 CLI 提交",
        )
    ]
    with transaction(ctx) as db:
        for m in seq(d["materials"], 50) if d["materials"] else []:
            kind = expect(m["kind"])
            h = expect(m["sha"])
            need(
                kind in ("图纸", "掩码", "原文", "链接", "声音", "图片", "视频")
                and re.fullmatch("[a-f0-9]{64}", h),
                "请填材料类型和原件摘要",
            )
            status = permission(db, h)
            rows.append(dict(类型=kind, 材料=h[:16], 许可=status, 结论="禁止附带外发"))
    dump(ctx, "preview.json", dict(preview=preview, rows=rows))
    return result(
        f"预占 {preview['held']} 分 · 项目剩余 {preview['remaining']} 分 · 占用 {preview['concurrent']}/{preview['slots']}",
        rows,
        [preview["cancellation"], "供应商余额、队列及最终费用待核。仅将文字纳入委托。"],
        approval=preview["approval"],
        source_hashes=[m["sha"] for m in d["materials"]],
    )
