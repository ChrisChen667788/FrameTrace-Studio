"""371–380. Local procurement rehearsal and anonymous review diagnostics.

Custodian-only tasks 371–374 and 380 accept provider inputs. Reviewer worksheets
375–379 never take an identity map, supplier quote or a real reviewer identity.
"""

from copy import deepcopy
from itertools import combinations

from PIL import Image

from ..art_review.scene import PROVIDERS, SLOTS, WEIGHTS, as_png, decode, examine, token
from ..production_lab.delivery_common import (
    checksum,
    codes,
    day,
    digest,
    encoded,
    fields,
    flag,
    integer,
    need,
    rows,
    seq,
)
from ..production_lab.delivery_panel import checked_vote, demo_image, make_scene
from .base import Task
from .ops_common import export, unique

NOTICE = ["仅供本地复核。未验证许可原件、身份或报价，不发单、不采纳、不替换原稿。"]
CHANNELS = tuple(PROVIDERS)
USES = ("review", "edit", "publish")


def report(name, title, data, columns, table, files=None):
    return export(
        name,
        title,
        {**data, "adopted": False, "keep_original": True},
        columns,
        table,
        warnings=NOTICE,
        files=files,
    )


def quote(d):
    scene = make_scene(d["scene"])
    n = integer(d["count"], 1, 10000)
    limit = integer(d["cap_fen"], 0, 10**7)
    budget = integer(d["budget_fen"])
    need(3 * limit * n <= budget, "三家硬上限之和超出项目预算")
    table = []
    for channel, entry in fields(d["rates"], CHANNELS).items():
        r = fields(entry, "contract block_pixels block_fen base_fen")
        need(checksum(r["contract"]) == scene.contract, "报价题面不一致")
        block = integer(r["block_pixels"], 1, 10**9)
        blocks = (scene.brief["width"] * scene.brief["height"] + block - 1) // block
        unit = integer(r["base_fen"]) + blocks * integer(r["block_fen"])
        need(unit <= limit, "单张含起步费报价超过统一硬上限")
        table.append(
            {
                "channel": PROVIDERS[channel],
                "blocks": blocks,
                "unit_fen": unit,
                "total_fen": n * unit,
            }
        )
    table.sort(key=lambda r: r["channel"])
    return report(
        "pixel-quote",
        f"三家同题共 {3 * n} 张，按每张向上取整计块",
        {
            "contract": scene.contract,
            "ceiling_fen": 3 * limit * n,
            "estimate_fen": sum(r["total_fen"] for r in table),
            "rates": table,
        },
        "channel blocks unit_fen total_fen",
        table,
    )


def permission_rows(d, scene, required):
    date = day(d["as_of"])
    table = []
    for channel in CHANNELS:
        entry = fields(d["licenses"], CHANNELS)[channel]
        issues = []
        if entry is None:
            issues = ["missing"]
        else:
            r = fields(entry, "contract from until revoked uses")
            need(checksum(r["contract"]) == scene.contract, "许可与场景不匹配")
            start, end = day(r["from"]), day(r["until"])
            need(start <= end, "许可起止日期倒置")
            if not start <= date <= end:
                issues.append("date")
            if flag(r["revoked"]):
                issues.append("revoked")
            allowed = codes(r["uses"], 0, 3)
            need(set(allowed) <= set(USES), "用途未登记")
            issues += sorted(set(required) - set(allowed))
        table.append(
            {
                "channel": PROVIDERS[channel],
                "blocked": bool(issues),
                "issues": " ".join(issues),
            }
        )
    return table


def permissions(d):
    scene = make_scene(d["scene"])
    required = codes(d["required"], 1, 3)
    need(set(required) <= set(USES), "用途未登记")
    table = permission_rows(d, scene, required)
    blocked = sum(r["blocked"] for r in table)
    return report(
        "use-rights",
        f"三家中有 {blocked} 家需要补充许可",
        {"blocked": blocked, "checks": table, "verified": False},
        "channel blocked issues",
        table,
    )


def intake(d):
    """Recheck the actual local images and declared terms before blinded export."""
    scene = make_scene(d["scene"])
    need(
        max(scene.brief["width"], scene.brief["height"]) <= 1024,
        "内部小样长边限 1024 像素",
    )
    limit = integer(d["cap_fen"], 0, 10**7)
    need(integer(d["budget_fen"]) >= 3 * limit, "预算无法覆盖三家统一上限")
    round_no = integer(d["round_no"], 1, 10**9)
    rights = permission_rows(d, scene, ("review", "edit"))
    slots = set()
    missing = False
    for r in fields(d["candidates"], CHANNELS).values():
        fields(r, "slot contract cap_fen cost_fen image")
        need(r["slot"] in SLOTS, "图签应为 A、B 或 C")
        unique(slots, r["slot"])
        need(
            checksum(r["contract"]) == scene.contract
            and integer(r["cap_fen"]) == limit,
            "候选题面或限额不一致",
        )
        integer(r["cost_fen"], 0, limit)
        if r["image"] is None:
            missing = True
    if missing or any(r["blocked"] for r in rights):
        return None, {}
    images = {}
    seen = set()
    for r in d["candidates"].values():
        card, identity, raw = examine(scene, r["image"])
        need(not card["issues"], "有候选未通过画幅、锁区或有效像素检查")
        unique(seen, identity)
        img = decode(raw)
        need(img.getchannel("A").getextrema() == (255, 255), "盲评小样需要全不透明图片")
        images[r["slot"]] = img.convert("RGB")
    pack = {
        "round_no": round_no,
        "contract": scene.contract,
        "images": {s: digest(as_png(images[s])) for s in SLOTS},
    }
    return {**pack, "batch": token(pack)}, images


def hold(name):
    return report(
        name,
        "图或许可缺失，保留原稿",
        {"status": "hold", "review_slot": None},
        "slot",
        [],
    )


def blind(d):
    pack, images = intake(d)
    if not pack:
        return hold("anonymous-cards")
    table = [{"slot": s, "sha256": pack["images"][s]} for s in SLOTS]
    files = {s + ".png": as_png(images[s]) for s in SLOTS}
    files["anonymous-batch.json"] = encoded(pack)
    return report(
        "anonymous-cards",
        "生成去除文件元数据的三张匿名小样",
        {"pack": pack},
        "slot sha256",
        table,
        files,
    )


def detail(d):
    pack, images = intake(d)
    if not pack:
        return hold("detail-strip")
    width, height = images["A"].size
    x, y, w, h = seq(d["crop"], 4, 4)
    integer(w, 1, width - integer(x, 0, width - 1))
    integer(h, 1, height - integer(y, 0, height - 1))
    scale = integer(d["scale"], 1, 8)
    need(max(w, h) * scale <= 1024, "细节放大后长边限 1024 像素")
    strip = Image.new("RGB", (3 * w * scale, h * scale))
    table = []
    for i, s in enumerate(SLOTS):
        crop = images[s].crop((x, y, x + w, y + h))
        strip.paste(
            crop.resize((w * scale, h * scale), Image.Resampling.NEAREST),
            (i * w * scale, 0),
        )
        table.append(
            {
                "slot": s,
                "start": i * w * scale,
                "end": (i + 1) * w * scale,
                "detail_sha256": digest(crop.tobytes()),
            }
        )
    return report(
        "detail-strip",
        "从左到右按 A、B、C 等比例放大相同像素区域",
        {"batch": pack["batch"], "crop": d["crop"], "scale": scale, "columns": table},
        "slot start end detail_sha256",
        table,
        {"details.png": as_png(strip)},
    )


def batch(d):
    pack = fields(d["pack"], "round_no contract images batch")
    hashes = {checksum(v) for v in fields(pack["images"], SLOTS).values()}
    need(len(hashes) == 3, "图像指纹重复")
    expected = token(
        {
            "round_no": integer(pack["round_no"], 1, 10**9),
            "contract": checksum(pack["contract"]),
            "images": pack["images"],
        }
    )
    need(expected == pack["batch"], "场景或匿名图片已改变，请重新核对批次")
    return expected


def rotation(d):
    key = batch(d)
    order = codes(d["first"], 3, 3)
    need(set(order) == set(SLOTS), "首席呈现顺序不合法")
    table = []
    for i in range(integer(d["seats"], 2, 5)):
        offset = i % 3
        a, b, c = order[offset:] + order[:offset]
        table.append({"seat": i + 1, "first": a, "second": b, "third": c})
    return report(
        "seat-order",
        "按席位轮转呈现顺序，每三个席位平衡一次位置",
        {"batch": key, "orders": table},
        "seat first second third",
        table,
    )


def align(d):
    key = batch(d)
    order = codes(d["order"], 3, 3)
    need(set(order) == set(SLOTS), "图签顺序错误")
    table = []
    aligned = {}
    for s, r in zip(
        order, rows(d["cards"], "sha256 scores", minimum=3, maximum=3), strict=True
    ):
        need(
            checksum(r["sha256"]) == d["pack"]["images"][s],
            "评委收到的图片与指定图序不符",
        )
        aligned[s] = r["scores"]
        fields(r["scores"], WEIGHTS)
        table.append(dict(slot=s, **r["scores"]))
    checked_vote(aligned)
    return report(
        "align-ballot",
        "还原匿名图签与分项评分，供主持人对齐",
        {"batch": key, "aligned": aligned},
        "slot fidelity material light composition",
        table,
    )


def defects(d):
    key = batch(d)
    seen = set()
    groups = {}
    for r in rows(d["marks"], "batch seat slot part issue", minimum=0):
        need(r["batch"] == key and r["slot"] in SLOTS, "批次或图签错误")
        need(
            r["part"] in ("body", "joint", "label", "background")
            and r["issue"] in ("missing", "offset", "extra", "blur"),
            "部位或问题类别未登记",
        )
        group = (r["slot"], r["part"], r["issue"])
        unique(seen, (*group, integer(r["seat"], 1, 5)))
        groups[group] = groups.get(group, 0) + 1
    table = [
        {"slot": k[0], "part": k[1], "issue": k[2], "reports": v}
        for k, v in sorted(groups.items(), key=lambda x: (-x[1], x[0]))
    ]
    return report(
        "issue-clusters",
        f"按部位合并为 {len(table)} 处匿名复查项",
        {"batch": key, "issues": table},
        "slot part issue reports",
        table,
    )


def sensitivity(d):
    key = batch(d)
    scores = d["ratings"]
    _, preferred, _ = checked_vote(scores)
    margin = integer(d["margin"], 1, 30)
    table = []
    for s in SLOTS:
        modified = {
            t: {
                k: max(0, min(100, v + (-margin if t == s else margin)))
                for k, v in scores[t].items()
            }
            for t in SLOTS
        }
        ranks, winner, _ = checked_vote(modified)
        worst = next(r for r in ranks if r["id"] == s)
        table.append(
            {
                "slot": s,
                "low": worst["score"],
                "eligible_at_low": worst["eligible"],
                "stable_lead": winner == s == preferred,
            }
        )
    return report(
        "rating-margin",
        "逐张下调自身并上调其他候选，复核首位稳定性",
        {"batch": key, "scenarios": table},
        "slot low eligible_at_low stable_lead",
        table,
    )


def votes(d):
    key = batch(d)
    count = integer(d["expected"], 2, 5)
    seen = set()
    seats = []
    for r in rows(d["ballots"], "seat batch aligned", minimum=0, maximum=count):
        need(r["batch"] == key, "评分批次不一致")
        unique(seen, integer(r["seat"], 1, count))
        ranks, preferred, status = checked_vote(r["aligned"])
        seats.append((r["aligned"], preferred, status, {v["id"]: v for v in ranks}))
    return seats, count - len(seats)


def pairwise(d):
    seats, missing = votes(d)
    table = []
    wins = dict.fromkeys(SLOTS, 0)
    for a, b in combinations(SLOTS, 2):
        left = right = draw = excluded = 0
        for _, _, _, rank in seats:
            if not (rank[a]["eligible"] and rank[b]["eligible"]):
                excluded += 1
            elif rank[a]["score"] == rank[b]["score"]:
                draw += 1
            elif rank[a]["score"] > rank[b]["score"]:
                left += 1
            else:
                right += 1
        if left != right:
            wins[a if left > right else b] += 1
        table.append(
            {
                "a": a,
                "b": b,
                "left": left,
                "right": right,
                "draw": draw,
                "excluded": excluded,
            }
        )
    cycle = (
        not missing
        and all(v == 1 for v in wins.values())
        and not any(v["excluded"] for v in table)
    )
    return report(
        "pairwise-cycle",
        "出现循环偏好，请复查分歧"
        if cycle
        else "已列出两两比较，缺票或未达标不推算首位",
        {"missing": missing, "cycle": cycle, "pairs": table},
        "a b left right draw excluded",
        table,
    )


def review(d):
    pack, _ = intake(d)
    if not pack:
        return hold("review-dossier")
    need(pack == d["pack"], "返回小样与评票批次不一致")
    seats, missing = votes(d)
    table = [
        {"position": i, "status": v[2], "first": v[1]} for i, v in enumerate(seats, 1)
    ]
    preferred = None
    if missing:
        status = "incomplete"
    else:
        lower = {s: {k: min(v[0][s][k] for v in seats) for k in WEIGHTS} for s in SLOTS}
        _, first, lower_status = checked_vote(lower)
        if lower_status == "tie" or any(v[2] == "tie" for v in seats):
            status = "tie"
        elif first is None or any(v[1] != first for v in seats):
            status = "disputed"
        else:
            preferred = first
            status = "manual_review"
    return report(
        "review-dossier",
        "匿名意见一致，交人工复核原件" if preferred else "缺票、并列或分歧，保留原稿",
        {
            "status": status,
            "batch": pack["batch"],
            "review_slot": preferred,
            "missing": missing,
            "ballots": table,
        },
        "position status first",
        table,
    )


def features():
    brief = {
        "task": "S3",
        "prompt": "泵体孔位细节",
        "camera": "正交正视",
        "constraints": "保留孔位",
        "width": 16,
        "height": 16,
    }
    contract = make_scene(brief).contract
    licenses = {
        c: {
            "contract": contract,
            "from": "2026-01-01",
            "until": "2026-12-31",
            "uses": ["review", "edit"],
            "revoked": False,
        }
        for c in CHANNELS
    }
    scope = {
        "scene": ("同题场景", brief),
        "as_of": ("内部复核日期", "2026-04-01"),
        "licenses": ("三家许可声明，缺件填 null", licenses),
    }
    ceiling = {
        "cap_fen": ("单家单张上限，分", 12),
        "budget_fen": ("三家总预算，分", 72),
    }
    candidates = {
        c: {
            "slot": s,
            "contract": contract,
            "cap_fen": 12,
            "cost_fen": 8,
            "image": demo_image(i * 70),
        }
        for i, (c, s) in enumerate(zip(CHANNELS, "CAB", strict=True))
    }
    manager = {
        **scope,
        **ceiling,
        "round_no": ("评审批次号，每轮更换", 1),
        "candidates": ("主持人私有图签与小样，缺图填 null", candidates),
    }
    pack, _ = intake({k: v[1] for k, v in manager.items()})
    packet = {"pack": ("373 的匿名批次", pack)}
    order = ["B", "C", "A"]
    scores = {
        s: {"fidelity": f, "material": 85, "light": 80, "composition": 82}
        for s, f in zip(SLOTS, (82, 93, 80), strict=True)
    }
    ballots = {
        "expected": ("应到席位数", 2),
        "ballots": (
            "对齐后的匿名票",
            [
                {"seat": i, "batch": pack["batch"], "aligned": deepcopy(scores)}
                for i in (1, 2)
            ],
        ),
    }
    rates = {
        c: {"contract": contract, "block_pixels": 100, "block_fen": i, "base_fen": 2}
        for i, c in enumerate(CHANNELS, 1)
    }
    marks = [
        {
            "batch": pack["batch"],
            "seat": i,
            "slot": "A",
            "part": "joint",
            "issue": "offset",
        }
        for i in (1, 2)
    ]
    return [
        Task(
            371,
            "像素计块报价",
            "同题比较 Codex Image、Seedream 和 MiniMax 的每张起步费与像素块成本。",
            {
                "scene": scope["scene"],
                **ceiling,
                "count": ("每家张数", 2),
                "rates": ("三家模拟含税计价，分", rates),
            },
            quote,
            "不足整块向上取整，总预算覆盖三家全额上限。",
            "单张超限、题面不一或总预算不足拒绝。",
        ),
        Task(
            372,
            "许可用途缺口",
            "分开核对三家同题小样的审阅、编辑、发布用途和有效期。",
            {**scope, "required": ("所需用途", ["review", "publish"])},
            permissions,
            "示例三家均缺发布许可。",
            "许可撤回、过期或缺件均阻断。",
        ),
        Task(
            373,
            "匿名小样导出",
            "主持人核对同题、限价和审阅编辑许可，按私有图签移除元数据。",
            manager,
            blind,
            "输出三张不透明 PNG 和匿名批次，原输入仅供主持人。",
            "缺图或许可不足时不导出图片。",
        ),
        Task(
            374,
            "同位细节对照带",
            "对三家匿名小样裁出同一像素窗口，以最近邻放大并横排。",
            {
                **manager,
                "crop": ("左、上、宽、高", [4, 4, 8, 8]),
                "scale": ("整数倍数", 4),
            },
            detail,
            "示例生成 96 × 32 像素对照带。",
            "裁区越界或长边超限拒绝。",
        ),
        Task(
            375,
            "席位轮换图序",
            "从匿名批次制定两至五席的循环呈现表，减少位置偏差。",
            {**packet, "first": ("第一席图序", order), "seats": ("席位数", 3)},
            rotation,
            "三席各图首位一次。",
            "重复图签或批次摘要不符拒绝。",
        ),
        Task(
            376,
            "按图回填匿名票",
            "用匿名批次的 PNG 指纹逐张核对回票实际图序，恢复分项评分。",
            {
                **packet,
                "order": ("实际呈现顺序", order),
                "cards": (
                    "逐张摘要与评分",
                    [
                        {"sha256": pack["images"][s], "scores": deepcopy(scores[s])}
                        for s in order
                    ],
                ),
            },
            align,
            "评分按匿名图签还原。",
            "错图序、漏图或缺项拒绝。",
        ),
        Task(
            377,
            "部位缺陷聚合",
            "按图签、部位、问题类别合并不同席位提出的复查项。",
            {**packet, "marks": ("匿名部位标记", marks)},
            defects,
            "同一部位同类问题统计独立席位数。",
            "同席重复标记拒绝。",
        ),
        Task(
            378,
            "评分误差敏感性",
            "用各维度允许误差扰动匿名票，复核技术门槛和领先稳定性。",
            {
                **packet,
                "ratings": ("一张匿名票", scores),
                "margin": ("各项误差上限", 3),
            },
            sensitivity,
            "自身取下界、其他取上界，截在 0 至 100 分。",
            "超出评分范围或误差为零拒绝。",
        ),
        Task(
            379,
            "循环偏好排查",
            "统计三组匿名候选两两得票、平局和技术淘汰，查找偏好循环。",
            {**packet, **ballots},
            pairwise,
            "三方各领先一组且无缺票或淘汰才标循环。",
            "重复席位或混批拒绝。",
        ),
        Task(
            380,
            "盲评原件回核",
            "重新计算原件导出指纹，核对三家成本、许可和当批匿名票的对应关系。",
            {**manager, **packet, **ballots},
            review,
            "各席与逐项最低分均同选才给人工复查图签，仍保留原稿。",
            "缺图、缺票、并列、分歧或无许可不推荐图签。",
        ),
    ]
