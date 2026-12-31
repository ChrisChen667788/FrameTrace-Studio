"""391–400. Evidence preparation and manual review queues; never sign or release."""

from collections import defaultdict
from itertools import pairwise
from math import ceil

from ..production_lab.delivery_common import (
    checksum,
    codes,
    day,
    digest,
    encoded,
    flag,
    integer,
    need,
    rows,
    text,
)
from .base import Task
from .ops_common import export, identifier, unique


def freshness(d):
    as_of = day(d["as_of"])
    table = []
    for r in rows(d["sources"], "id observed max_days", "id"):
        age = (as_of - day(r["observed"])).days
        need(age >= 0, "观察日晚于复核日")
        remaining = integer(r["max_days"], 0, 100000) - age
        table.append(
            {
                "id": r["id"],
                "age": age,
                "remaining_days": remaining,
                "stale": remaining < 0,
            }
        )
    table.sort(key=lambda r: r["remaining_days"])
    return export(
        "source-age",
        f"{sum(r['stale'] for r in table)} 项观察需刷新",
        {"sources": table},
        "id age remaining_days stale",
        table,
    )


def corroborate(d):
    threshold = integer(d["minimum"], 1, 50)
    subjects = codes(d["claims"])
    groups = defaultdict(set)
    for r in rows(d["citations"], "id claim origin stance", "id", minimum=0):
        need(
            r["claim"] in subjects and r["stance"] in ("support", "oppose"),
            "未登记的断言或立场",
        )
        groups[r["claim"], r["stance"]].add(identifier(r["origin"]))
    table = []
    for key in subjects:
        support = len(groups[key, "support"])
        oppose = len(groups[key, "oppose"])
        table.append(
            {
                "claim": key,
                "support": support,
                "oppose": oppose,
                "review": oppose > 0 or support < threshold,
            }
        )
    return export(
        "origin-count",
        f"{sum(r['review'] for r in table)} 项断言有反证或原始来源不足",
        {"claims": table},
        "claim support oppose review",
        table,
        warnings=["原始来源代号由填写人归并，数量不能证明独立性或真实性。"],
    )


def redact(d):
    source = text(d["body"], 100000)
    need(
        digest(source.encode()) == checksum(d["source_sha256"]),
        "原文已变化，请重新标记",
    )
    table = []
    output = list(source)
    last = 0
    for r in rows(d["spans"], "start end"):
        start = integer(r["start"], last, len(source) - 1)
        last = integer(r["end"], start + 1, len(source))
        need("\n" not in source[start:last], "请逐行标记")
        output[start:last] = ["█"] * (last - start)
        table.append({"start": start, "end": last, "characters": last - start})
    raw = "".join(output).encode()
    return export(
        "masked-spans",
        f"已按标记遮盖 {len(table)} 处文字",
        {"masked_sha256": digest(raw), "spans": table},
        "start end characters",
        table,
        warnings=["仅遮盖指定范围。原始输入仍保存在本地任务包中，外发前请逐字复查。"],
        files={"masked.txt": raw},
    )


def sample(d):
    seed = identifier(d["seed"])
    percent = integer(d["percent"], 1, 100)
    strata = defaultdict(list)
    for r in rows(d["items"], "id group", "id", maximum=3000):
        key = identifier(r["group"])
        strata[key].append((digest(encoded([seed, key, r["id"]])), r["id"]))
    table = []
    for group, items in sorted(strata.items()):
        for rank, (_, name) in enumerate(
            sorted(items)[: ceil(len(items) * percent / 100)], 1
        ):
            table.append({"group": group, "size": len(items), "rank": rank, "id": name})
    return export(
        "review-sample",
        f"从 {len(strata)} 层抽取 {len(table)} 项人工复核",
        {"selection": table},
        "group size rank id",
        table,
        warnings=["请先冻结样本池和种子，防止事后挑选。"],
    )


def independence(d):
    authors = {}
    for r in rows(d["works"], "id makers", "id"):
        authors[r["id"]] = set(codes(r["makers"]))
    reviews = defaultdict(set)
    for r in rows(d["reviews"], "work seat", minimum=0):
        need(r["work"] in authors, "评审对象未登记")
        unique(reviews[r["work"]], identifier(r["seat"]))
    n = integer(d["minimum"], 1, 50)
    table = []
    for k, m in authors.items():
        eligible = len(reviews[k] - m)
        table.append(
            {
                "work": k,
                "self_reviews": len(reviews[k] & m),
                "eligible": eligible,
                "short": max(0, n - eligible),
            }
        )
    return export(
        "review-roles",
        f"{sum(r['short'] for r in table)} 个复核席位待补",
        {"works": table},
        "work self_reviews eligible short",
        table,
        warnings=["仅比较填写的人员代号，不证明身份或实际履职。"],
    )


def retest(d):
    current = checksum(d["revision"])
    issues = {
        r["id"]: identifier(r["fixer"]) for r in rows(d["issues"], "id fixer", "id")
    }
    results = {}
    for r in rows(d["tests"], "issue revision reviewer passed", minimum=0):
        key = identifier(r["issue"])
        need(key in issues and key not in results, "复测项重复或未登记")
        same = checksum(r["revision"]) == current
        independent = identifier(r["reviewer"]) != issues[key]
        outcome = flag(r["passed"])
        if not same:
            results[key] = "stale"
        elif not independent:
            results[key] = "self"
        else:
            results[key] = "recorded" if outcome else "failed"
    table = [{"issue": k, "status": results.get(k, "missing")} for k in issues]
    revisit = [r["issue"] for r in table if r["status"] != "recorded"]
    return export(
        "retest-register",
        f"需补复测 {len(revisit)} 项，未关闭任何问题",
        {"revisit": revisit, "checks": table, "closed": 0},
        "issue status",
        table,
    )


def variants(d):
    languages = codes(d["languages"], 1, 30)
    formats = codes(d["formats"], 1, 30)
    index = {}
    for r in rows(
        d["assets"], "id language format revision", "id", minimum=0, maximum=900
    ):
        k = r["language"], r["format"]
        need(
            k[0] in languages and k[1] in formats and k not in index,
            "未登记或重复的交付组合",
        )
        index[k] = r
        identifier(r["revision"])
    revision = identifier(d["revision"])
    table = []
    for lang in languages:
        for fmt in formats:
            r = index.get((lang, fmt))
            state = (
                "missing"
                if not r
                else ("same" if r["revision"] == revision else "stale")
            )
            table.append(
                {
                    "language": lang,
                    "format": fmt,
                    "id": r["id"] if r else None,
                    "state": state,
                }
            )
    return export(
        "renditions",
        f"{sum(r['state'] != 'same' for r in table)} 个交付组合缺失或过版",
        {"variants": table},
        "language format id state",
        table,
    )


def audience(d):
    audience_codes = set(codes(d["audiences"]))
    permitted = {}
    for r in rows(d["assets"], "id allowed", "id"):
        allowed = set(codes(r["allowed"], 0))
        need(allowed <= audience_codes, "许可受众未登记")
        permitted[r["id"]] = allowed
    table = []
    for r in rows(d["packs"], "id audience assets", "id", maximum=100):
        audience = identifier(r["audience"])
        need(audience in audience_codes, "交付受众未登记")
        assets = codes(r["assets"], 1, 100)
        need(set(assets) <= set(permitted), "包内含未知文件")
        blocked = [key for key in assets if audience not in permitted[key]]
        table.append(
            {
                "pack": r["id"],
                "blocked_count": len(blocked),
                "remove": " ".join(blocked),
            }
        )
    return export(
        "audience-check",
        f"{sum(r['blocked_count'] > 0 for r in table)} 个包含范围外材料",
        {"packs": table, "sent": False},
        "pack blocked_count remove",
        table,
        warnings=["仅核对声明的受众清单，未更改权限或发送文件。"],
    )


def screening(d):
    end = integer(d["frames"], 1, 10**8)
    minimum = integer(d["minimum"], 1, 50)
    marks = defaultdict(list, {0: [], end: []})
    for r in rows(d["windows"], "seat start end", minimum=0):
        seat = identifier(r["seat"])
        a = integer(r["start"], 0, end - 1)
        b = integer(r["end"], a + 1, end)
        marks[a].append((seat, 1))
        marks[b].append((seat, -1))
    active = defaultdict(int)
    table = []
    short = 0
    for a, b in pairwise(sorted(marks)):
        for seat, delta in marks[a]:
            active[seat] += delta
        count = sum(v > 0 for v in active.values())
        if count < minimum:
            short += b - a
        table.append(
            {"start": a, "end": b, "viewers": count, "missing": max(0, minimum - count)}
        )
    return export(
        "screening-coverage",
        f"{short} 帧未达声明审片人数",
        {"short_frames": short, "intervals": table},
        "start end viewers missing",
        table,
        warnings=["仅核对审片区间声明，无法证明实际观看。"],
    )


def dossier(d):
    release = checksum(d["release"])
    gates = ("picture", "sound", "rights", "source", "reopen")
    reports = {}
    seen = set()
    for r in rows(
        d["reports"], "gate release evidence outcome", minimum=0, maximum=len(gates)
    ):
        gate = r["gate"]
        need(gate in gates and gate not in reports, "报告类型未登记或有重复")
        unique(seen, checksum(r["evidence"]))
        need(r["outcome"] in ("clear", "redo", "unknown"), "报告结论不合法")
        reports[gate] = r["outcome"] if checksum(r["release"]) == release else "stale"
    table = [{"gate": k, "status": reports.get(k, "missing")} for k in gates]
    blocked = [r["gate"] for r in table if r["status"] != "clear"]
    issues = codes(d["open_issues"], 0)
    stage = "hold" if blocked or issues else "manual_review"
    return export(
        "review-queue",
        f"{len(blocked)} 类报告待补核，另有 {len(issues)} 项未结问题",
        {
            "release": release,
            "stage": stage,
            "blocked": blocked,
            "open_issues": issues,
            "checks": table,
            "signed": False,
            "published": False,
        },
        "gate status",
        table,
        warnings=[
            "仅汇总填写的报告结论，没有验证报告内容、签名或身份。即使齐全，仍待独立人员核验。"
        ],
    )


def features():
    body = "样例代号 ABCD"
    reports = [
        {"gate": k, "release": "a" * 64, "evidence": s * 64, "outcome": "clear"}
        for k, s in zip(
            ("picture", "sound", "rights", "source", "reopen"), "bcdef", strict=True
        )
    ]
    return [
        Task(
            391,
            "证据观察时效",
            "按各项可接受观察日龄，列出需要重新取证的来源。",
            {
                "as_of": ("复核日", "2026-03-01"),
                "sources": (
                    "观察日与最大日龄",
                    [{"id": "S", "observed": "2026-02-01", "max_days": 21}],
                ),
            },
            freshness,
            "示例超过时限 7 天，恰好到期仍有效。",
            "未来观察日拒绝。",
        ),
        Task(
            392,
            "断言同源与反证",
            "把转载归并到原始来源，保留反证和无来源断言。",
            {
                "claims": ("待上屏断言", ["C1", "C2"]),
                "minimum": ("最少支持来源数", 2),
                "citations": (
                    "引用代号、原始来源和立场",
                    [
                        {"id": "R1", "claim": "C1", "origin": "O", "stance": "support"},
                        {"id": "R2", "claim": "C1", "origin": "O", "stance": "support"},
                        {"id": "R3", "claim": "C1", "origin": "X", "stance": "oppose"},
                    ],
                ),
            },
            corroborate,
            "两条同源支持只计一次，C2 保留缺证状态。",
            "未知断言拒绝。",
        ),
        Task(
            393,
            "锁版文字遮盖",
            "先校验原文摘要，再按字符位置等长遮盖，另存核阅稿。",
            {
                "body": ("脱敏练习文本", body),
                "source_sha256": ("标记时的 UTF-8 摘要", digest(body.encode())),
                "spans": ("码点区间，0 起算，结束不含", [{"start": 5, "end": 9}]),
            },
            redact,
            "导出 masked.txt，报告不回显原文。",
            "版本变化或遮盖区间交叠拒绝。",
        ),
        Task(
            394,
            "分层复查抽样",
            "冻结种子与分层编号，用摘要顺序选取各层复核项。",
            {
                "seed": ("预登记种子", "audit1"),
                "percent": ("每层抽查百分数", 50),
                "items": (
                    "材料与分层",
                    [
                        {"id": "A", "group": "X"},
                        {"id": "B", "group": "X"},
                        {"id": "C", "group": "Y"},
                    ],
                ),
            },
            sample,
            "各层向上取整，重排输入不改变结果。",
            "重复材料号拒绝。",
        ),
        Task(
            395,
            "制作与复核人员交叉",
            "按作品计算参与制作的复核人数和剩余外部席位缺口。",
            {
                "minimum": ("所需独立人数", 2),
                "works": ("作品及制作人员代号", [{"id": "A", "makers": ["U1"]}]),
                "reviews": (
                    "复核席位代号",
                    [{"work": "A", "seat": "U1"}, {"work": "A", "seat": "U2"}],
                ),
            },
            independence,
            "自审不计，示例还缺一席。",
            "同人同件重复登记拒绝。",
        ),
        Task(
            396,
            "修订后复测挂接",
            "将问题修复者、复测者和复测对象的版本摘要关联。",
            {
                "revision": ("待复核版本摘要", "a" * 64),
                "issues": ("问题与修复者", [{"id": "I1", "fixer": "U1"}]),
                "tests": (
                    "逐项最近复测",
                    [
                        {
                            "issue": "I1",
                            "revision": "b" * 64,
                            "reviewer": "U2",
                            "passed": True,
                        }
                    ],
                ),
            },
            retest,
            "旧版通过记录仍需重测。",
            "同一问题多份最近结果拒绝。",
        ),
        Task(
            397,
            "语言画幅交付组合",
            "按全部语言与画幅的组合检查缺件和过版文件。",
            {
                "revision": ("目标修订", "V2"),
                "languages": ("语言", ["zh", "en"]),
                "formats": ("画幅", ["wide", "tall"]),
                "assets": (
                    "现有版本",
                    [{"id": "A", "language": "zh", "format": "wide", "revision": "V1"}],
                ),
            },
            variants,
            "示例一件过版，三件缺失。",
            "重复语言画幅组合拒绝。",
        ),
        Task(
            398,
            "分受众装包复核",
            "按包内每件材料的允许受众生成移除建议。",
            {
                "audiences": ("受众范围", ["staff", "guest"]),
                "assets": (
                    "材料和许可声明",
                    [
                        {"id": "A", "allowed": ["staff"]},
                        {"id": "B", "allowed": ["staff", "guest"]},
                    ],
                ),
                "packs": (
                    "拟交付内容",
                    [{"id": "P", "audience": "guest", "assets": ["A", "B"]}],
                ),
            },
            audience,
            "访客包建议移除 A，不发出任何文件。",
            "未知材料拒绝。",
        ),
        Task(
            399,
            "审片人数覆盖区间",
            "累加逐帧不同审片席位数，重叠回看不重复计人。",
            {
                "frames": ("总帧数", 100),
                "minimum": ("逐帧最少人数", 2),
                "windows": (
                    "席位观看区间，结束不含",
                    [
                        {"seat": "S1", "start": 0, "end": 100},
                        {"seat": "S1", "start": 25, "end": 70},
                        {"seat": "S2", "start": 50, "end": 100},
                    ],
                ),
            },
            screening,
            "前 50 帧人数不足。",
            "观看区间越界拒绝。",
        ),
        Task(
            400,
            "送审版本汇总",
            "逐项绑定画面、声音、许可、来源和复开报告，列出旧版和未结问题。",
            {
                "release": ("拟送审包摘要", "a" * 64),
                "reports": ("五类报告的版本、摘要和申报结论", reports),
                "open_issues": ("未结问题编号", ["I1"]),
            },
            dossier,
            "有未结问题则暂缓，全部齐备仍待人工审核。",
            "重复使用同一报告摘要拒绝。",
        ),
    ]
