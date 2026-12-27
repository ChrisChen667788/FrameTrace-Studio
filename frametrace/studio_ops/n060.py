from .n059 import *

SPEC = spec(
    "词锚与动作校正",
    "人工标记录音中的词首样点（句内从零计）及全片动作帧。输出校准后的动作表，偏差超过两帧时须复看。",
    grid(
        "anchors",
        "句号、原词、句内样点、动作帧",
        [dict(id="S01-01", word="示意图", sample=0, action=5)],
    ),
    kind="film",
)


def align(lines, anchors, batch):
    byid = {r["id"]: r for r in lines}
    limits = {r["id"]: r["samples"] for r in batch.get("takes", [])}
    output = []
    last = -1
    for a in seq(anchors, 2000):
        r = byid.get(a["id"])
        word = expect(a["word"], 48)
        need(r and word in r["text"], "锚词须能定位到原句")
        sample = r["first_sample"] + whole(
            a["sample"], 0, limits.get(a["id"], r["samples"]) - 1
        )
        need(sample > last, "词首必须按录音严格递增")
        last = sample
        f = min(r["end"] - 1, (sample + 1000) // 2000)
        delta = whole(a["action"], 0, lines[-1]["end"] - 1) - sample / 2000
        output.append(
            dict(
                id=r["id"],
                word=word,
                sample=sample,
                corrected=f,
                error=round(delta, 4),
                review=abs(delta) > 2,
            )
        )
    return output


def run(ctx, d):
    batch = latest(ctx, "n058") if ctx.latest("n059") else {}
    if batch:
        expiry(batch["until"])
        need(
            latest(ctx, "n059")["batch"] == fingerprint(batch)
            and batch["sheet"] == latest(ctx, "n057")["sha256"],
            "请重新定剪",
        )
    rows = align(manifest(ctx), d["anchors"], batch)
    dump(ctx, "action-track.json", rows)
    (ctx.out / "words.tsv").write_text(
        "sample\tframe\tsentence\n"
        + "".join(f"{r['sample']}\t{r['corrected']}\t{r['id']}\n" for r in rows)
    )
    return result(
        f"{len(rows)} 个词锚 · {sum(r['review'] for r in rows)} 个须重看",
        [
            {
                "锚词": r["word"],
                "原误差（帧）": r["error"],
                "建议动作帧": r["corrected"],
            }
            for r in rows
        ],
        anchors=rows,
        ready=not any(r["review"] for r in rows),
        until=batch.get("until"),
    )
