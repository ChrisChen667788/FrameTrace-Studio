"""51–52. Bind metric captions to original values and prepare a three-way art review."""

from datetime import date
from html import escape
from secrets import SystemRandom

from PIL import Image, ImageDraw

from ..advisor.datafilm import (
    LABELS,
    boolean,
    check,
    checksum,
    code,
    digest,
    film_shortlist,
    film_sources,
    integer,
    pointer,
    rows,
    text,
)
from ..art_review.scene import (
    PROVIDERS,
    SLOTS,
    Scene,
    decode,
    examine,
    grade,
    preview,
    unbox,
)
from ..art_review.sheet import prepare
from ..power_review.common import artifact, fields, png, sha256


def freeze(metric, document):
    return digest([metric, document])


def _clock(seconds):
    return f"00:{seconds // 60:02}:{seconds % 60:02},000"


def sources(d):
    fields(d, "documents metrics approved audience")
    audience = text(d["audience"])
    result = film_sources({"documents": d["documents"], "metrics": d["metrics"]})
    cards, script, subtitles, issues = [], [], [], []
    pending = {}
    for raw, m in zip(d["metrics"], result["metrics"], strict=True):
        ref = m["ref"]
        check(type(ref) is dict, "每个屏幕数值都需要原始文件与指针")
        source = d["documents"][ref["document"]]
        ident = m["id"]
        e = raw["evidence"]
        scope = text(e["boundary"])
        version = code(source["version"])
        published = text(source["published"])
        check(date.fromisoformat(published).isoformat() == published, "发布日期无效")
        denominator = integer(pointer(source, raw["denominator_pointer"]), 1)
        check(denominator == integer(raw["denominator"], 1), "分母不符")
        check(raw["denominator_pointer"] != ref["pointer"], "分母需单独定位")
        pin = freeze(raw, source)
        if d["approved"].get(ident) != pin:
            pending[ident] = pin
            issues.append(f"{ident} 原始材料或口径未核准，撤下对应镜头")
            continue
        start = 4 * len(cards)
        badge = f"[{ident} · {LABELS[m['category']]}] {m['label']} {m['value']} {m['unit']} · 样本 {denominator}"
        subtitle = escape(badge, quote=False)
        subtitles.append(
            f"{len(cards) + 1}\n{_clock(start)} --> {_clock(start + 4)}\n{subtitle}\n"
        )
        script.append(
            f"{subtitle}　{escape(m['caption'])}　{escape(scope)}　{version} · {published}　{escape(ref['document'] + ref['pointer'])}"
        )
        cards.append(
            {
                **m,
                "badge": badge,
                "version": version,
                "published": published,
                "denominator": denominator,
                "denominator_pointer": raw["denominator_pointer"],
                "pin": pin,
                "boundary": scope,
                "start_s": start,
                "end_s": start + 4,
            }
        )
    artifacts = []
    if cards:
        artifacts = [
            artifact(
                "claims.md",
                "text/markdown",
                "# " + escape(audience) + " · 数值核稿\n\n" + "\n\n".join(script),
            ),
            artifact("claims.srt", "application/x-subrip", "\n".join(subtitles)),
        ]
    return {
        "cards": cards,
        "pending": pending,
        "artifacts": artifacts,
        "issues": issues,
        "scope": "按已审摘要核对输入和角标，不鉴定数据真伪。撤下项需重新排时。",
    }


def concept(d):
    fields(d, "audience candidates evidence scene approval cap_fen variants ballot")
    shortlist = film_shortlist({k: d[k] for k in ("audience", "candidates")})
    ids = [c["evidence"] for c in shortlist["topics"]]
    check(len(ids) == len(set(ids)), "同一证据不可重复占位")
    evidence = {k: checksum(d["evidence"][k]) for k in ids}
    scene = d["scene"].copy()
    scene["prompt"] = (
        text(scene["prompt"], 4096)
        + "\n"
        + "\n".join(
            f"{v['topic']} · {LABELS[v['category']]} · {v['caption']} [{v['evidence']}]"
            for v in shortlist["topics"]
        )
    )
    frozen = Scene.parse(scene)
    check(
        frozen.reference is not None and frozen.brief["protected"], "需已审参考和保护区"
    )
    cost = integer(d["cap_fen"])
    work = prepare(scene)
    contract = digest([work["contract"], evidence, cost, d["audience"]])
    result = {
        **shortlist,
        "contract": contract,
        "scope": "仅导入本机材料，评委只接收 blind.png 和轮次票号。回执及许可待外部核实。",
        "winner": None,
        "sent": False,
        "issues": [],
        "fees_fen": 0,
        "retain": "reference",
    }
    approval = d["approval"]
    if not (
        approval["licensed"] is True and approval["sha256"] == work["referenceSha256"]
    ):
        result["issues"].append("底图未获许可或底图已变更")
        return result
    result["artifacts"] = [
        artifact(
            "brief.txt",
            "text/plain",
            work["text"] + f"\n轮次指纹 {contract}\n每家总预算 {cost} 分\n",
        )
    ]
    variants = d["variants"]
    check(type(variants) is dict and set(variants) <= set(PROVIDERS), "候选渠道不符")
    result["fees_fen"] = sum(integer(v["used_fen"]) for v in variants.values())
    if set(variants) != set(PROVIDERS):
        result["issues"].append("等待三家同题原稿，保留已审底图")
        return result
    previews, private = {}, {}
    for provider in PROVIDERS:
        v = fields(
            variants[provider],
            "contract cap_fen used_fen licensed sha256 version image",
        )
        used = integer(v["used_fen"])
        check(text(v["version"]), "缺模型版本")
        if v["contract"] != contract or integer(v["cap_fen"]) != cost or used > cost:
            result["issues"].append("题面、上限或费用不符")
            continue
        if not boolean(v["licensed"]) or sha256(unbox(v["image"])[1]) != v["sha256"]:
            result["issues"].append("候选许可与原件不符")
            continue
        card, identity, _ = examine(frozen, v["image"])
        result["issues"].extend(card["issues"])
        if identity in previews:
            result["issues"].append("候选图重复")
        previews[identity] = card["preview"]
        private[identity] = provider
    if result["issues"]:
        return result
    ballot = d["ballot"]
    if ballot is None:
        order = list(previews)
        SystemRandom().shuffle(order)
    else:
        order = rows(ballot["order"], 3, 3)
        check(set(order) == set(previews), "原图已变更，请重开匿名评审")
    ticket = digest(
        [
            contract,
            order,
            {
                k: [v["version"], v["sha256"], v["used_fen"]]
                for k, v in variants.items()
            },
        ]
    )
    sheet = Image.new("RGB", (1024, 2 * (288 + 24)), "#182332")

    draw = ImageDraw.Draw(sheet)
    for i, (label, url) in enumerate(
        zip(
            ("REF", *SLOTS),
            [preview(frozen.reference)] + [previews[k] for k in order],
            strict=True,
        )
    ):
        im = decode(unbox(url)[1])
        im.thumbnail((500, 280), Image.Resampling.LANCZOS)
        x, y = i % 2 * 512, i // 2 * 312
        sheet.paste(im, (x + 256 - im.width // 2, y + 144 - im.height // 2), im)
        draw.text((x + 240, y + 288), label, fill="#f0f6ff", font_size=16)
    result["artifacts"].append(artifact("blind.png", "image/png", png(sheet)))
    result["blind"] = {"order": order, "ticket": ticket}
    if ballot is not None:
        check(
            ticket == ballot["ticket"] and ballot["independent"] is True,
            "盲评票失效或缺独立声明",
        )
        decision = grade(
            ballot["ratings"],
            {k: private[h] for k, h in zip(SLOTS, order, strict=True)},
        )
        result["issues"].extend(decision["issues"])
        result["decision"] = decision
        result["receipts"] = {
            p: {k: v[k] for k in ("version", "sha256", "used_fen")}
            for p, v in variants.items()
        }
        if decision["winner"]:
            result["winner"] = decision["ranking"][0]["provider"]
    return result
