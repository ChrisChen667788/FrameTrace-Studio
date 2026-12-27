"""Audition original and candidate WAV in context, without changing the current selection."""

from .x402 import select, master, save, need, result, spec, text, latest_mix

SPEC = spec(
    "波形与逐句对听",
    "先运行 n057。留空选择第一句及最近一条授权补录，或在四轨时间线的旁白轨拖选样点并对听。超窗录音可听，不能直接定剪。",
    text("line", "句号（留空选择第一句）"),
    text("take", "补录记录编号（留空自动选择）"),
    kind="film",
)


def run(ctx, d):
    sheet, lines, _, options = select(ctx, {"choose": {}})
    uid = d["line"] or lines[0]["id"]
    idx = next((i for i, row in enumerate(lines) if row["id"] == uid), None)
    need(idx is not None, "请选择有效句号")
    current = lines[idx]
    total = current["samples"]
    head, choices, regions = latest_mix(ctx, sheet["sha256"])
    valid = [o for o in options if o["句号"] == uid]
    permitted = {(o["句号"], o["记录编号"]) for o in options}
    unavailable = [k for k, v in choices.items() if (k, v) not in permitted]
    # Never attempt to open an expired or restricted take, even when it was
    # the last committed selection. Writes still recheck the complete batch.
    choices = {k: v for k, v in choices.items() if k not in unavailable}
    regions = {k: v for k, v in regions.items() if k in choices}
    rid = d["take"] or choices.get(uid) or (valid[0]["记录编号"] if valid else "")
    original = master(ctx)
    start = lines[max(0, idx - 1)]["first_sample"]
    end = lines[min(len(lines) - 1, idx + 1)]["end"] * 2000
    offset = current["first_sample"] - start
    # Shared sample origin, without trimming the candidate's tail on overflow.
    a = original[2 * start : 2 * end]
    save(ctx.out / "original.wav", a)
    meta = None
    if rid:
        _, _, selected, _ = select(
            ctx, {"choose": {uid: rid}, "review": True}, audition=True
        )
        meta, pcm = selected[0]
        save(ctx.out / "candidate.wav", pcm)
    return result(
        uid + " · 原声及相邻句" + (" · 含补录" if meta else ""),
        valid,
        [f"超窗 {meta['extra']} 帧，请延镜或重录"] if meta and meta["extra"] else [],
        head=head,
        unavailable=unavailable,
        choose=choices,
        regions=regions,
        line=current,
        offset=offset,
        samples=total,
        take=rid,
        sheet=sheet["sha256"],
        meta=meta,
        until=meta["until"] if meta else None,
        lines=[
            dict(id=l["id"], text=l["text"], start=l["start"], end=l["end"])
            for l in lines
        ],
    )
