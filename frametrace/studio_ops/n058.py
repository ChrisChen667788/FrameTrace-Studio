from .n057 import *

SPEC = spec(
    "连续三句补录收件",
    "从校音单指定句号开始，依次上传 1–3 个 48 kHz 单声道 16 位 WAV。保留原速，超窗时先生成延镜建议。",
    text("first", "第一句", "S01-01"),
    text("actor", "授权凭证编号"),
    text("until", "有效期（含）", ""),
    text("sheet", "预期校音单摘要（留空读取最新）"),
    toggle("ok", "已获内部使用授权"),
    *(upload(f"wav{i}", f"第 {i} 条录音", ".wav", i == 1) for i in (1, 2, 3)),
    kind="film",
)


def pick(lines, d):
    need(d["ok"] is True, "请核对补录许可")
    expiry(d["until"])
    expect(d["actor"], 80)
    a = next((i for i, r in enumerate(lines) if r["id"] == d["first"]), None)
    need(a is not None, "句号不存在")
    data = []
    for j in range(3):
        wav = d[f"wav{j + 1}"]
        if not wav:
            continue
        need(j == len(data) and a + j < len(lines), "须连续上传，不能超过片尾")
        r = lines[a + j]
        pcm = raw(wav)
        data.append(
            (
                dict(
                    id=r["id"],
                    key=r["key"],
                    until=d["until"],
                    samples=len(pcm) // 2,
                    extra=max(0, math.ceil(len(pcm) / 4000) - r["samples"] // 2000),
                    sha256=hashlib.sha256(pcm).hexdigest(),
                ),
                pcm,
            )
        )
    need(data, "请上传录音")
    return data


def run(ctx, d):
    base = latest(ctx, "n057")
    need(not d.get("sheet") or d["sheet"] == base["sha256"], "校音单已更新，请重新读取")
    need(
        [r["key"] for r in base["lines"]] == [r["key"] for r in manifest(ctx)],
        "请更新校音单",
    )
    data = pick(base["lines"], d)
    rows = []
    for row, pcm in data:
        save(ctx.out / (row["id"] + ".wav"), pcm)
        rows.append(row)
    doc = dict(
        takes=rows,
        until=d["until"],
        actor=d["actor"],
        sheet=base["sha256"],
        ready=all(not r["extra"] for r in rows),
    )
    dump(ctx, "takes.json", doc)
    return result(
        f"{len(rows)} 条补录 · " + ("可听审" if doc["ready"] else "需延镜或补录"),
        [
            {"句号": r["id"], "样点": r["samples"], "至少延镜（帧）": r["extra"]}
            for r in rows
        ],
        **doc,
    )
