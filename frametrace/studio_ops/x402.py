"""Pick sentence-level retakes from existing, authorized batches only."""

from .n059 import *
from ..workbench import unpack, checked
from ..egress8 import check_run
from array import array
from ..cinema_audio import analyze

SPEC = spec(
    "逐句选录与原声回退",
    "从本修订的补录历史中逐句选择。先留空生成候选清单，再填句号和记录编号。未选句自动回落原声。生成前后文连听、波形数据与完整混音，不改原片。",
    grid("choose", "句号 → 补录记录编号，空值回原声", {}),
    grid("regions", "可选 · 句号 → [首样点, 末样点不含, 淡化样点]", {}),
    text("head", "预期选录记录编号，首版填 -"),
    text("sheet", "预期校音单指纹"),
    num("pad", "前后连听帧数", 24, 0, 120, step=1),
    toggle("review", "已逐句核对授权、讲者和读法"),
    kind="film",
)


def check_audio(prev, data, after):
    def samples(b):
        return array("h", b)

    def rms(a):
        return round(math.sqrt(sum(i * i for i in a) / max(1, len(a))), 1)

    cur = samples(data)
    need(cur, "补录缺少样点")
    left = samples(prev)
    right = samples(after)
    edge = max(
        abs((left[-1] if left else 0) - cur[0]),
        abs((right[0] if right else 0) - cur[-1]),
    )
    ambient = rms(left[-2400:] + right[:2400])
    signal = rms(cur[:2400] + cur[-2400:])
    warnings = []
    if edge > 4000:
        warnings.append("切点突跳，检查呼吸尾音")
    if abs(20 * math.log10((signal + 1) / (ambient + 1))) > 18:
        warnings.append("句边能量差超过 18 dB，复听底噪")
    if max(map(abs, cur)) >= 32767:
        warnings.append("有满幅样点")
    step = max(1, len(cur) // 240)
    return dict(
        jump=edge,
        edge_rms=signal,
        ambient_rms=ambient,
        warnings=warnings,
        envelope=[
            [min(cur[i : i + step]), max(cur[i : i + step])]
            for i in range(0, len(cur), step)
        ],
    )


def latest_mix(ctx, sheet):
    # Look up immutable decisions only. Never derive audio from an old, expired mix.
    with ctx.store.tx() as db:
        previous = db.execute(
            "select * from studio_run where pid=? and v=? and op='x402' order by seq desc limit 1",
            (ctx.pid, ctx.v),
        ).fetchone()
    if not previous:
        return "-", {}, {}
    row = unpack(previous)
    if row["result"]["data"]["sheet"] != sheet:
        return row["rid"], {}, {}
    inputs = row["inputs"]
    return (
        row["rid"],
        {k: v for k, v in inputs["choose"].items() if v},
        inputs.get("regions", {}),
    )


def punch(a, b, region):
    """Use equal offsets in source/take and preserve every sample outside [u,v)."""
    need(
        type(region) is list
        and len(region) == 3
        and all(type(x) is int for x in region),
        "选区应为三个整数",
    )
    u, v, fade = region
    need(
        0 <= u < v <= len(a) // 2 and 0 <= fade <= min((v - u) // 2, 4800),
        "选区或淡化超出句窗",
    )
    need(len(b) <= len(a) and u < len(b) // 2, "补录超窗或选区缺少补录")
    part = array("h", b[u * 2 : v * 2].ljust((v - u) * 2, b"\0"))
    if fade:
        original = array("h", a[u * 2 : v * 2])
        for k in range(fade):
            w = (k + 1) / (fade + 1)
            for i in (k, -1 - k):
                part[i] = round((1 - w) * original[i] + w * part[i])
    return a[: u * 2] + part.tobytes() + a[v * 2 :]


def protect(ctx, lines, changed):
    from .n047 import current

    if not changed or not ctx.latest("n045"):
        return
    timeline = current(ctx, "最新编辑")
    if timeline["independent"]:
        return
    segments = {s["id"]: s for s in ctx.report["shots"]}
    for cut in timeline["cuts"]:
        if cut["locked"] or "旁白" in cut.get("locks", []):
            start = segments[cut["source"]]["start_frame"] + cut["offset"]
            need(
                not any(
                    l["id"] in changed
                    and l["start"] < start + cut["frames"]
                    and l["end"] > start
                    for l in lines
                ),
                cut["id"] + " 旁白受保护，请先解除该轨锁",
            )


def select(ctx, d, *, audition=False):
    sheet = latest(ctx, "n057")
    lines = manifest(ctx)
    need(
        [x["key"] for x in lines] == [x["key"] for x in sheet["lines"]], "校音单已变化"
    )
    choices = d["choose"]
    need(
        type(choices) == dict
        and set(choices) <= {l["id"] for l in lines}
        and all(isinstance(k, str) for k in choices.values()),
        "输入本片句号与录音记录号",
    )
    with ctx.store.tx() as db:
        rows = [
            unpack(r)
            for r in db.execute(
                "select * from studio_run where pid=? and v=? and op='n058' order by seq desc",
                (ctx.pid, ctx.v),
            )
        ]
    selected = []
    options = []
    for row in rows:
        rid = row["rid"]
        batch = row["result"]["data"]
        if batch["sheet"] != sheet["sha256"]:
            continue
        try:
            check_run(ctx.store, row)
            expiry(batch["until"])
        except ValueError:
            continue
        for meta in batch["takes"]:
            uid = meta["id"]
            options.append(
                {
                    "句号": uid,
                    "记录编号": rid,
                    "超窗帧": meta["extra"],
                    "授权截止": meta["until"],
                }
            )
            if choices.get(uid) != rid:
                continue
            need(
                d["review"] is True and (audition or not meta["extra"]),
                "补录超窗或未完成听审",
            )
            ctx.dependencies[rid] = row
            data = raw(checked(ctx.store, row, uid + ".wav").read_bytes())
            need(hashlib.sha256(data).hexdigest() == meta["sha256"], "录音摘要不符")
            selected.append((meta | dict(rid=rid, actor=batch["actor"]), data))
    need(
        len(selected) == sum(bool(v) for v in choices.values()),
        "部分录音不存在、已过期或校音单不匹配",
    )
    positions = {line["id"]: i for i, line in enumerate(lines)}
    selected.sort(key=lambda x: positions[x[0]["id"]])
    return sheet, lines, selected, options


def run(ctx, d):
    sheet, lines, selected, options = select(ctx, d)
    original = master(ctx)
    head, old, previous = latest_mix(ctx, sheet["sha256"])
    need(not d.get("head") or head == d["head"], "另一窗口已修改选录，请重新读取")
    need(not d.get("sheet") or d["sheet"] == sheet["sha256"], "校音单已更新，请刷新")
    choices = {k: v for k, v in d["choose"].items() if v}
    regions = d.get("regions", {})
    need(type(regions) is dict and set(regions) <= set(choices), "选区必须对应已选录音")
    changed = {
        k
        for k in set(old) | set(choices)
        if old.get(k) != choices.get(k) or previous.get(k) != regions.get(k)
    }
    protect(ctx, lines, changed)
    lookup = {x["id"]: x for x in lines}
    patches = []
    checks = {}
    for meta, clip in selected:
        uid = meta["id"]
        row = lookup[uid]
        window = original[row["start"] * 4000 : row["end"] * 4000]
        unmodified = clip
        u, v = 0, len(clip) // 2
        if uid in regions:
            clip = punch(window, clip, regions[uid])
            u, v, _ = regions[uid]
            meta = meta | dict(
                take_sha256=meta["sha256"],
                sha256=hashlib.sha256(clip).hexdigest(),
                region=regions[uid],
                samples=len(clip) // 2,
            )
        checks[uid] = analyze(window[2 * u : 2 * v], unmodified[2 * u : 2 * v])
        patches.append((meta, clip))
    mixed = splice(original, lines, patches) if patches else original
    save(ctx.out / "mix.wav", mixed)
    pad = whole(d["pad"], 0, 120) * 4000
    picks = {m["id"]: m for m, _ in patches}
    reports = []
    warnings = []
    for line in lines:
        uid = line["id"]
        start = line["first_sample"] * 2
        end = start + line["samples"] * 2
        record = dict(
            id=uid,
            first=start // 2,
            samples=line["samples"],
            chosen=picks.get(uid, "原声"),
        )
        if uid in picks:
            record["analysis"] = checks[uid]
            warnings.extend(uid + " · " + s for s in checks[uid]["warnings"])
            if uid in regions:
                start += regions[uid][0] * 2
                end = line["first_sample"] * 2 + regions[uid][1] * 2
            record["metrics"] = check_audio(
                mixed[max(0, start - 4800) : start],
                mixed[start:end],
                mixed[end : end + 4800],
            )
            warnings.extend(uid + " · " + s for s in record["metrics"]["warnings"])
            start = line["first_sample"] * 2
            end = start + line["samples"] * 2
            for label, pcm in [("A", original), ("B", mixed)]:
                save(
                    ctx.out / (uid + "-" + label + ".wav"),
                    pcm[max(0, start - pad) : end + pad],
                )
        reports.append(record)
    dump(ctx, "decisions.json", reports)
    return result(
        f"{len(selected)} 句补录 · {len(lines) - len(selected)} 句原声 · {len(options)} 个候选",
        options,
        warnings,
        sheet=sheet["sha256"],
        until=min((r["until"] for r in picks.values()), default=None),
        chosen=list(picks.values()),
        sha256=digest(ctx.out / "mix.wav"),
    )
