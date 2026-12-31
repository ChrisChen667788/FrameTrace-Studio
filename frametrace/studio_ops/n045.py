"""Four linked tracks in a non-destructive edit decision list."""

from ..production import *
from ..projects import Project, Shot
from ..media import _cues, pronounce
from html import escape
import copy

SPEC = spec(
    "导演简报与四轨草剪",
    "读取当前影片，或按新增资料分章。各镜同一时基，独立标记证据、对象、镜头和旁白。新资料留在派生草稿。",
    text("goal", "本片要解答什么？", "观众应能从原文复核演示结论"),
    area("brief", "另起简报或讲义，留空读取影片", ""),
    option("audience", "受众", "内部审片", "学员", "工程师"),
    num("chapter", "每章镜数上限", 18, 1, 24, step=1),
    num("seconds", "每章秒数上限，0 不限，长镜单列", 0, 0, 1800, step=1),
    num("target", "成片目标秒数，0 不限", 0, 0, 1800, step=1),
    kind="film",
)


def whole(x, a, b):
    need(type(x) == int and a <= x <= b, f"请使用 {a} 至 {b} 的整数")
    return x


def latest(ctx, k):
    r = ctx.latest(k)
    need(r and r.get("data"), "先在本次修订运行 " + k)
    return r["data"]


def schedule(cuts, cap, seconds=0):
    limit = whole(seconds, 0, 1800) * 24
    chapter = 1
    previous = origin = 0
    whole(cap, 1, 24)
    f = 0
    ids = set()
    for i, c in enumerate(seq(cuts, 240)):
        n = whole(c["frames"], 1, 1440)
        need(c["id"] not in ids, "镜头标识重复")
        ids.add(c["id"])
        if i - previous >= cap or (limit and i > previous and f - origin + n > limit):
            chapter += 1
            previous, origin = i, f
        c.update(start=f, end=f + n, sample=f * 2000, chapter=chapter)
        f += n
    return f


def build(ctx, d):
    goal = expect(d["goal"], 260)
    cap = whole(d["chapter"], 1, 24)
    raw = d["brief"].strip()
    items = []
    if raw:
        for line, para in enumerate(raw.splitlines(), 1):
            # A new page label supersedes the previous one for the remaining
            # sentences on this line, including every chunk of a long sentence.
            # Never use a later sentence's marker for an earlier claim.
            page_label = ""
            for unit in re.split("(?<=[。！？!?])", para):
                page = re.search(
                    r"(?:第\s*([0-9]{1,5})\s*页|(?<![A-Za-z0-9])[Pp]\.?\s*([0-9]{1,5})\b)",
                    unit.lstrip()[:18],
                )
                if page:
                    page_label = " · 第" + (page[1] or page[2]) + "页"
                for j in range(0, len(unit), 68):
                    s = unit[j : j + 68].strip()
                    if s:
                        items.append(
                            Shot(
                                id=f"S{len(items) % 24 + 1:02}",
                                title=s[:14],
                                text=s,
                                narration=s,
                                quote=s,
                                source=f"待核讲义 · 行 {line}" + page_label,
                            )
                        )
                    need(len(items) <= 240, "最多 240 镜，请拆分材料")
    else:
        items = ctx.project.shots
    doc = dict(
        version=3,
        seconds=d.get("seconds", 0),
        target=whole(d.get("target", 0), 0, 1800),
        goal=goal,
        audience=d["audience"],
        cap=cap,
        fps=24,
        hz=48000,
        cuts=[],
        objects={},
        claims={},
        voices={},
        independent=bool(raw),
        pending=["原文复核", "画面素材", "录音母带"]
        if raw
        else ([] if ctx.report else ["原片渲染"]),
    )
    need(doc["audience"] in SPEC["fields"][2]["options"], "未知受众")
    for i, s in enumerate(items):
        key = fingerprint([ctx.pid, s.origin or i, s.source, s.quote])[:15]
        k = "K" + key
        doc["claims"][k] = dict(
            source=s.source, quote=s.quote, scope="待核" if raw else "项目原文"
        )
        obj = "M" + (s.asset[:16] or key)
        doc["objects"][obj] = dict(asset=s.asset, motion=s.motion)
        voices = []
        for j, p in enumerate(_cues(s.narration)):
            uid = f"{key}.{j + 1}"
            doc["voices"][uid] = dict(text=p, read=pronounce(p, s.lexicon), claim=k)
            voices.append(uid)
        frames = s.window or max(
            72, min(1440, math.ceil(len(s.narration) * 1440 / s.wpm) + s.lead + s.tail)
        )
        measured = False
        if not raw and ctx.report and ctx.report.get("shots"):
            r = ctx.report["shots"][i]
            need(r["id"] == s.id, "已有影片与项目镜号不符")
            frames = r["frames"]
            measured = True
        doc["cuts"].append(
            dict(
                id=f"C{i + 1:03}",
                source=s.id,
                object=obj,
                claim=k,
                voices=voices,
                shot=s.model_dump(),
                locked=s.locked,
                frames=frames,
                verified=measured,
                offset=0,
            )
        )
    doc["frames"] = schedule(doc["cuts"], cap, doc["seconds"])
    doc["programFrames"] = doc["frames"]
    return doc


def output(ctx, doc):
    length = doc.get("programFrames", doc["frames"])
    notes = (
        ["讲义来源待人工复核，缺模型、原声和画面，先用静音样卡预览"]
        if doc["independent"]
        else []
    )
    if doc.get("target") and abs(length - doc["target"] * 24) > 24:
        notes.append(f"距目标时长 {length / 24 - doc['target']:+.2f} 秒")
    if doc.get("seconds") and any(
        c["frames"] > doc["seconds"] * 24 for c in doc["cuts"]
    ):
        notes.append("长镜超过章长，已单列")
    token = fingerprint(doc)
    dump(ctx, "timeline.json", dict(document=doc, sha256=token))
    return result(
        f"{len(doc['cuts'])} 镜 · {doc['cuts'][-1]['chapter']} 章 · 成片 {length} 帧",
        [
            {
                "镜号": c["id"],
                "章": c["chapter"],
                "帧": f"{c['start']}–{c['end'] - 1}",
                "成片样点": c.get("programSample", c["sample"]),
                "保护层": "全部" if c["locked"] else "、".join(c.get("locks", [])),
                "内容": c["shot"]["title"],
                "时长": "原片" if c["verified"] else "草剪",
            }
            for c in doc["cuts"]
        ],
        notes,
        document=doc,
        sha256=token,
    )


def run(ctx, d):
    return output(ctx, build(ctx, d))
