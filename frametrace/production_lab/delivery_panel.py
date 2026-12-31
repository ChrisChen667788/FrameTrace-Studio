"""221–230 · Three-channel evidence checks. Always dry; never adopt artwork."""

import base64
from copy import deepcopy

from PIL import Image

from ..art_review.scene import PROVIDERS, SLOTS, WEIGHTS, Scene, as_png, examine, grade
from .core import Feature
from .delivery_common import (
    checksum,
    code,
    day,
    digest,
    encoded,
    fields,
    flag,
    integer,
    need,
    result,
    rows,
    text,
)

CHANNELS = tuple(PROVIDERS)
DISCLAIMER = ["离线演练。独立评委、供应商原件和许可需另验。不得据此替换原稿或发单。"]


def make_scene(value):
    need(
        type(value) is dict
        and not (
            set(value)
            - {
                "task",
                "prompt",
                "camera",
                "constraints",
                "height",
                "width",
                "protected",
                "reference",
            }
        ),
        "题面字段不完整或含未知字段",
    )
    code(value.get("task"))
    need(
        "reference" not in value or type(value["reference"]) is str,
        "参考图必须是本地图片数据",
    )
    return Scene.parse(value)


def freeze(d):
    scene = make_scene(d["scene"])
    limit = integer(d["cap_fen"], 0, 10**7)
    key = digest(encoded([scene.contract, limit]))
    return result(
        "生成三份同题核对标识",
        {
            "contract": scene.contract,
            "reference": scene.brief["referenceSha256"],
            "channels": {ch: {"frozen": key, "cap_fen": limit} for ch in CHANNELS},
            "adopted": False,
        },
        "brief-lock",
        DISCLAIMER,
    )


def quote(d):
    on = day(d["as_of"])
    quoted = 0
    cap = integer(d["cap_fen"], 0, 10**7)
    repeats = integer(d["repeats"], 1, 10000)
    fields(d["quotes"], CHANNELS)
    deal = 3 * cap * repeats
    need(deal <= integer(d["budget_fen"]), "预算无法容纳三家同题的全部上限")
    sources = set()
    for ch in CHANNELS:
        r = fields(d["quotes"][ch], "model price_fen expires source")
        code(r["model"])
        sources.add(checksum(r["source"]))
        need(day(r["expires"]) >= on, "有报价过期，待更新")
        quoted += integer(r["price_fen"], 0, cap) * repeats
    need(len(sources) == 3, "需要三份可区分的报价条目指纹")
    return result(
        f"报价合计 {quoted} 分，按上限预留 {deal} 分",
        {
            "quoted_fen": quoted,
            "ceiling_fen": deal,
            "spare_fen": d["budget_fen"] - deal,
            "verified_quote": False,
        },
        "quotation",
        DISCLAIMER,
    )


def capacity(d):
    total = integer(d["budget_fen"])
    held = 0
    for r in rows(d["balances"], "id state fen", "id", minimum=0):
        need(
            r["state"] in ("pending", "settled", "released", "unknown"), "未知预占状态"
        )
        amount = integer(r["fen"])
        if r["state"] != "released":
            held += amount
    available = total - held
    need(available >= 0, "在途与已付已超过上限")
    unit = 3 * integer(d["cap_fen"], 1, 10**7)
    groups, unused = divmod(available, unit)
    return result(
        f"尚可负担 {groups} 个完整同题组",
        {"available_fen": available, "groups": groups, "unused_fen": unused},
        "exposure",
        ["未确认订单仍占用预算。未发起预占或扣费。"],
    )


def pixel_gate(d):
    scene = make_scene(d["scene"])
    fields(d["channels"], CHANNELS)
    cap = integer(d["cap_fen"], 0, 10**7)
    seen = set()
    fingerprints = {}
    for ch in CHANNELS:
        r = fields(d["channels"][ch], "contract cap_fen authorized image")
        need(flag(r["authorized"]), "有候选缺内部核查许可")
        need(
            integer(r["cap_fen"], 0, 10**7) == cap
            and checksum(r["contract"]) == scene.contract,
            "题面或单家上限不一致",
        )
        need(type(r["image"]) is str, "需要图片数据")
        card, key, raw = examine(scene, r["image"])
        need(not card["issues"], "、".join(card["issues"]))
        need(key not in seen, "存在完全相同的候选像素")
        seen.add(key)
        fingerprints[ch] = digest(raw)
    return result(
        "三张候选通过本地像素核对",
        {"files": fingerprints, "contract": scene.contract, "adopted": False},
        "pixel-check",
        DISCLAIMER,
    )


def checked_vote(scores):
    # Channel labels are required by grade's internal display formatter only.
    # Keep no mapping and expose only anonymous fields.
    card = grade(scores, dict(zip(SLOTS, CHANNELS, strict=True)))
    return (
        [
            {k: v for k, v in entry.items() if k != "provider"}
            for entry in card["ranking"]
        ],
        card["winner"],
        card["status"],
    )


def ballots(d):
    count = integer(d["expected"], 2, 5)
    batch = code(d["batch"])
    panels = []
    for r in rows(d["seats"], "id batch aligned", "id", minimum=count, maximum=count):
        need(r["batch"] == batch, "不能混合不同批次")
        checked_vote(r["aligned"])
        panels.append(r["aligned"])
    return panels


def review(d):
    ranks, _, _ = checked_vote(d["ratings"])
    return result(
        "复算匿名分项贡献与技术门槛",
        {"scores": sorted(ranks, key=lambda x: x["id"]), "adopted": False},
        "ballot-check",
        DISCLAIMER,
    )


def conservative(d):
    seats = ballots(d)
    firsts = [checked_vote(r)[1] for r in seats]
    lower = {s: {k: min(r[s][k] for r in seats) for k in WEIGHTS} for s in SLOTS}
    _, slot, status = checked_vote(lower)
    consensus = slot is not None and all(x == slot for x in firsts)
    return result(
        "匿名评分一致，仍需核对原件" if consensus else "无唯一一致首选，保留原稿",
        {
            "floor": lower,
            "floor_status": status,
            "consensus": consensus,
            "keep_original": True,
            "adopted": False,
        },
        "floor",
        DISCLAIMER,
    )


def gaps(d):
    seats = ballots(d)
    limit = integer(d["delta"], 1, 100)
    flags = []
    for slot in SLOTS:
        for key in WEIGHTS:
            scores = [vote[slot][key] for vote in seats]
            spread = max(scores) - min(scores)
            if spread >= limit:
                flags.append({"slot": slot, "dimension": key, "spread": spread})
    return result(
        f"有 {len(flags)} 个匿名维度需复核",
        {"checks": flags, "adopted": False},
        "disagreement",
        DISCLAIMER,
    )


def feedback(d):
    project = code(d["project"])
    tag = code(d["tag"])
    active = {}
    for row in rows(d["events"], "id project tag batch action", "id"):
        code(row["tag"])
        code(row["project"])
        key = (row["project"], row["tag"], code(row["batch"]))
        need(row["action"] in ("reject", "withdraw"), "反馈类型不支持")
        if row["action"] == "reject":
            need(key not in active, "同场景同批次不能重复计算")
            active[key] = row["id"]
        else:
            need(key in active, "撤销缺少原反馈")
            del active[key]
    current = sorted(k[2] for k in active if k[:2] == (project, tag))
    return result(
        f"当前项目和风格有 {len(current)} 条有效负反馈",
        {"batches": current, "global_block": False, "preference_changed": False},
        "feedback",
        ["不跨项目学习，未改变服务商优先级。"],
    )


def reconcile(d):
    ledger = {
        r["id"]: integer(r["expected_fen"])
        for r in rows(d["orders"], "id expected_fen", "id")
    }
    net = {k: 0 for k in ledger}
    charged = set()
    for row in rows(d["events"], "id order type fen", "id"):
        k = code(row["order"])
        need(k in ledger, "流水无法关联订单")
        value = integer(row["fen"], 1)
        if row["type"] == "charge":
            need(k not in charged, "单笔订单重复扣款")
            charged.add(k)
            net[k] += value
        else:
            need(row["type"] == "refund" and net[k] >= value, "退款超额或流水顺序错误")
            net[k] -= value
    delta = {k: net[k] - v for k, v in ledger.items() if net[k] != v}
    return result(
        f"{len(delta)} 笔净额差异",
        {"net_fen": net, "deltas_fen": delta, "posted": False},
        "net-cost",
        ["不验证真实银行流水或发票，未执行核销。"],
    )


def retry_hold(d):
    flags = {}
    receipts = set()
    for r in rows(d["attempts"], "id key contract state receipt", "id"):
        k = code(r["key"])
        contract = checksum(r["contract"])
        state = text(r["state"])
        need(state in ("unknown", "rejected", "accepted"), "受理状态无效")
        old = flags.get(k)
        if old:
            need(old[0] == contract, "同一幂等标识对应不同请求")
            need(old[1] == "rejected", "受理中或受理不明，禁止补单")
        if state == "accepted":
            ref = code(r["receipt"])
            need(ref not in receipts, "受理单号复用")
            receipts.add(ref)
        else:
            need(r["receipt"] is None, "未受理条目不应有回执")
        flags[k] = (contract, state)
    holds = [k for k, v in flags.items() if v[1] == "unknown"]
    return result(
        f"{len(holds)} 笔状态不明需查单",
        {"lookup": holds, "accepted": len(receipts), "resubmitted": False},
        "idempotency",
        ["仅回放历史尝试，不重试。"],
    )


def demo_image(shade):
    img = Image.new("RGB", (16, 16), "white")
    img.paste((0, shade, 70), (4, 4, 12, 12))
    return (
        "data:image/png;base64,"
        + base64.b64encode(as_png(img.convert("RGBA"))).decode()
    )


def features():
    brief = {
        "task": "shot27",
        "prompt": "阀门结构示意",
        "camera": "正交正视",
        "constraints": "保持孔位",
        "width": 16,
        "height": 16,
    }
    contract = make_scene(brief).contract
    candidates = {
        k: {
            "contract": contract,
            "cap_fen": 0,
            "authorized": True,
            "image": demo_image(i * 70),
        }
        for i, k in enumerate(CHANNELS)
    }
    quotes = {
        k: {
            "model": "example-" + str(i),
            "price_fen": f,
            "expires": "2026-02-01",
            "source": digest(k.encode()),
        }
        for i, (k, f) in enumerate(zip(CHANNELS, (6, 7, 11), strict=True))
    }
    scores = {
        s: {"fidelity": f, "material": m, "light": 86, "composition": 82}
        for s, f, m in [("A", 91, 80), ("B", 84, 75), ("C", 73, 93)]
    }
    other = deepcopy(scores)
    other["A"]["light"] = 60
    other["C"]["material"] = 70
    panel = {
        "expected": ("预期席位数", 2),
        "batch": ("批次编号", "R1"),
        "seats": (
            "主持人按同一图序对齐后的匿名评分",
            [
                {"id": "J1", "batch": "R1", "aligned": scores},
                {"id": "J2", "batch": "R1", "aligned": other},
            ],
        ),
    }
    return [
        Feature(
            221,
            "同题任务指纹",
            "冻结同一题面、机位、锁区、参考图和每家预算。",
            {"scene": ("场景任务", brief), "cap_fen": ("每家上限 · 分", 11)},
            freeze,
            "三家题面相同，变更上限使冻结标识变化。",
            "无参考图时禁止声明锁区。",
        ),
        Feature(
            222,
            "报价与硬上限核算",
            "对照三家同题人民币含税报价条目、有效期和项目预算。",
            {
                "as_of": ("核算日期", "2026-01-01"),
                "quotes": ("三份演练报价", quotes),
                "repeats": ("同题组数", 2),
                "cap_fen": ("每家每次上限 · 分", 11),
                "budget_fen": ("可用预算 · 分", 66),
            },
            quote,
            "示例报价 48 分，按三家上限合计 66 分核对。",
            "即便总价合规，任一家超过上限仍拦截。",
        ),
        Feature(
            223,
            "剩余同题组数",
            "扣除已结算、在途和状态不明金额，再计算完整三家组数。",
            {
                "budget_fen": ("项目总额 · 分", 300),
                "cap_fen": ("每家上限 · 分", 20),
                "balances": ("已有订单", [{"id": "R1", "state": "unknown", "fen": 90}]),
            },
            capacity,
            "只计算完整三家份额，余款单列。",
            "状态不明不得当作已释放。",
        ),
        Feature(
            224,
            "三图像素预查",
            "按相同场景指纹和尺寸对照原图像素与锁区。",
            {
                "scene": ("场景与可选参考图", brief),
                "channels": ("三图 Data URL 与内部许可声明", candidates),
                "cap_fen": ("每家上限 · 分", 0),
            },
            pixel_gate,
            "三图逐一解码并记录摘要，无自动采用。",
            "缺图、无授权、像素重复、锁区改变均拒绝。",
        ),
        Feature(
            225,
            "匿名分项复算",
            "按既有评分器复算四项贡献，隔离供应商身份。",
            {"ratings": ("A/B/C 匿名评分", scores)},
            review,
            "保真低于 80 或总分低于 70 时标记不合格。",
            "缺一项评分或有小数时拒绝。",
        ),
        Feature(
            226,
            "多席保守复盘",
            "核对匿名席位是否一致，并用逐项最低分重新裁决。",
            panel,
            conservative,
            "只有每席和保守复算均唯一同选才标记一致，保留原稿。",
            "缺席、混批、平局或分歧不采纳。",
        ),
        Feature(
            227,
            "争议维度定位",
            "按匿名候选与维度查找评分极差，不回传评委身份。",
            {**panel, "delta": ("触发分差", 20)},
            gaps,
            "只报告达到分差阈值的维度与极差。",
            "重复席位或评分越界拒绝。",
        ),
        Feature(
            228,
            "场景负反馈撤回",
            "按项目、风格与批次核对有效反馈，避免跨场景污染。",
            {
                "project": ("项目代号", "P1"),
                "tag": ("风格标签", "cool"),
                "events": (
                    "历史反馈",
                    [
                        {
                            "id": "E1",
                            "project": "P1",
                            "tag": "cool",
                            "batch": "B1",
                            "action": "reject",
                        },
                        {
                            "id": "E2",
                            "project": "P1",
                            "tag": "cool",
                            "batch": "B1",
                            "action": "withdraw",
                        },
                    ],
                ),
            },
            feedback,
            "撤销后不再计入该批次，不改变默认渠道。",
            "无原记录禁止撤回。",
        ),
        Feature(
            229,
            "扣款与迟到退款复算",
            "逐笔核对单次扣款、分次退款后的净金额。",
            {
                "orders": ("本地预期净额", [{"id": "O1", "expected_fen": 9}]),
                "events": (
                    "按顺序的往来记录",
                    [
                        {"id": "C1", "order": "O1", "type": "charge", "fen": 15},
                        {"id": "R1", "order": "O1", "type": "refund", "fen": 5},
                    ],
                ),
            },
            reconcile,
            "示例净额 10 分，差额 1 分，不写账。",
            "重复扣款或退款超出已付时拦截。",
        ),
        Feature(
            230,
            "订单重复投递排查",
            "查找同一幂等标识的题面漂移、重复提交和不明受理。",
            {
                "attempts": (
                    "历史受理尝试",
                    [
                        {
                            "id": "A1",
                            "key": "K1",
                            "contract": contract,
                            "state": "unknown",
                            "receipt": None,
                        }
                    ],
                )
            },
            retry_hold,
            "状态不明只生成查单清单。",
            "受理不明时再次提交同一标识应拦截。",
        ),
    ]
