"""211–220 · Review business timelines, disclosure scope and capacity."""

import itertools
import unicodedata
from collections import defaultdict

from .core import Feature
from .delivery_common import (
    code,
    codes,
    day,
    flag,
    integer,
    need,
    result,
    rows,
    sheet,
    text,
)


def policy(d):
    when = day(d["as_of"])
    spans = []
    for r in rows(d["policies"], "id start until", "id"):
        start, end = day(r["start"]), day(r["until"])
        need(start < end, "失效日须晚于生效日")
        spans.append((start, end, r["id"]))
    spans.sort()
    need(
        all(cur[0] >= prev[1] for prev, cur in itertools.pairwise(spans)),
        "规则有效期交叠",
    )
    active = next((k for a, b, k in spans if a <= when < b), None)
    gaps = [
        [str(last[1]), str(cur[0])]
        for last, cur in itertools.pairwise(spans)
        if last[1] < cur[0]
    ]
    return result(
        f"时点适用版本 {active}" if active else "时点无可用版本",
        {"selected": active, "gaps": gaps},
        "policy",
        [] if active else ["核对版本空档，禁止直接使用最新版。"],
    )


def lifecycle(d):
    transitions = {
        "draft": {"submit": "waiting"},
        "waiting": {"return": "draft", "approve": "reviewed"},
        "reviewed": {"archive": "closed", "withdraw": "draft"},
        "closed": {},
    }
    state = "draft"
    author = None
    last = -1
    events = []
    for row in rows(d["events"], "seq actor action"):
        actor = code(row["actor"])
        stamp = integer(row["seq"])
        action = text(row["action"])
        need(stamp > last and action in transitions[state], "事件顺序或状态转换不合法")
        if action == "submit":
            author = actor
        if action in ("approve", "return"):
            need(actor != author, "提交人不能兼任复核人")
        last, state = stamp, transitions[state][action]
        events.append([last, state])
    return result(
        f"流程回放至 {state}",
        {"end": state, "trace": events},
        "flow",
        ["演练台账不核实操作者身份。"],
    )


def privileges(d):
    expected = {
        r["role"]: set(codes(r["allowed"], 0, 50))
        for r in rows(d["matrix"], "role allowed", "role")
    }
    records = []
    for r in rows(d["assignments"], "user role actual", "user"):
        target = expected.get(code(r["role"]))
        need(target is not None, "未登记角色")
        grants = set(codes(r["actual"], 0, 50))
        if grants != target:
            records.append(
                {
                    "user": r["user"],
                    "excess": sorted(grants - target),
                    "missing": sorted(target - grants),
                }
            )
    return result(
        f"{len(records)} 处岗位权限偏差",
        {"differences": records},
        "role-diff",
        ["待管理员复核，不写入任何权限。"] if records else [],
    )


def redact(d):
    data = rows(d["records"], "id fields", "id")
    keep = codes(d["allow"], maximum=50)
    masked = set(codes(d["mask"], 0, 50))
    need(not masked.intersection(keep), "字段不能同时保留和遮盖")
    safe = []
    excluded = 0
    for row in data:
        obj = row["fields"]
        need(type(obj) is dict and set(keep) <= obj.keys(), "记录缺少必需字段")
        filtered = {k: text(obj[k], 200) for k in keep}
        for k in masked & obj.keys():
            filtered[k] = "[已遮盖]"
        excluded += len(obj.keys() - filtered.keys())
        safe.append(filtered)
    return result(
        f"生成 {len(safe)} 行副本，省略 {excluded} 个字段",
        {"records": safe, "dropped": excluded},
        "reduced",
        ["请使用脱敏样例。保留字段仍需逐条人工复核。"],
    )


def normalized(s):
    return "".join(
        c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum()
    )


def aliases(d):
    tokens = [normalized(text(k, 80)) for k in codes_or_names(d["terms"])]
    need(all(tokens) and len(set(tokens)) == len(tokens), "禁用词清理后为空或重复")
    findings = []
    for ix, row in enumerate(rows(d["frames"], "frame surface content", maximum=300)):
        frame = integer(row["frame"])
        need(row["surface"] in ("ocr", "voice", "subtitle", "filename"), "未知材料来源")
        content = normalized(text(row["content"], 2000))
        hit = [n + 1 for n, t in enumerate(tokens) if t in content]
        if hit:
            findings.append(
                {"row": ix + 1, "frame": frame, "surface": row["surface"], "terms": hit}
            )
    return result(
        f"需复看 {len(findings)} 条",
        {"findings": findings},
        "word-screen",
        ["只扫描所提供文字。未检查原始音视频、图像、隐喻或同音词。"],
    )


def codes_or_names(value):
    need(type(value) is list and 1 <= len(value) <= 60, "提供 1 至 60 个关键词")
    return value


def queue(d):
    workers = integer(d["workers"], 1, 100000)
    cycle = integer(d["seconds"], 1, 3600)
    pending = integer(d["pending"])
    slots = rows(d["hours"], "arrivals", maximum=168)
    peak = pending
    trace = []
    for h, row in enumerate(slots, 1):
        arriving = integer(row["arrivals"])
        capacity = 3600 // cycle * workers
        served = min(capacity, pending + arriving)
        pending += arriving - served
        peak = max(peak, pending)
        trace.append([h, arriving, capacity, served, pending])
    return result(
        f"期末积压 {pending} 笔，小时末峰值 {peak} 笔",
        {"backlog": pending, "peak": peak, "hours": trace},
        "capacity",
        ["按整小时独立排班、到达即入队计算，整笔服务不跨小时。"],
        {"queue.csv": sheet(["hour", "in", "capacity", "served", "waiting"], trace)},
    )


def expiry(d):
    today = day(d["on"])
    horizon = integer(d["days"], 0, 3650)
    expired = []
    soon = []
    frozen = []
    for r in rows(d["assets"], "id expires hold", "id"):
        left = (day(r["expires"]) - today).days
        if flag(r["hold"]):
            frozen.append(r["id"])
        elif left < 0:
            expired.append(r["id"])
        elif left <= horizon:
            soon.append([r["id"], left])
    return result(
        f"已到期 {len(expired)} 件，冻结 {len(frozen)} 件",
        {"expired": expired, "pending": soon, "hold": frozen},
        "retention",
        ["冻结优先，日期按允许保留的最后一天解释。此表不执行清理。"],
    )


def perimeter(d):
    labels = {r["id"]: code(r["tenant"]) for r in rows(d["assets"], "id tenant", "id")}
    blocked = []
    for n, r in enumerate(rows(d["links"], "source target")):
        a, b = code(r["source"]), code(r["target"])
        need(a in labels and b in labels and a != b, "来源或接收对象不明确")
        if labels[a] != labels[b]:
            blocked.append(n + 1)
    return result(
        f"发现 {len(blocked)} 条跨域关系",
        {"out_of_scope": blocked},
        "boundary",
        ["跨域关系先隔离，核对授权后由原系统处理。"] if blocked else [],
    )


def citations(d):
    revisions = {
        r["id"]: (integer(r["revision"], 1), flag(r["active"]))
        for r in rows(d["rules"], "id revision active", "id")
    }
    edits = defaultdict(list)
    for r in rows(d["mentions"], "clip rule revision"):
        key = code(r["rule"])
        clip = code(r["clip"])
        rev = integer(r["revision"], 1)
        current, live = revisions.get(key, (None, False))
        if not live or current != rev:
            edits[clip].append(
                {
                    "rule": key,
                    "from_revision": rev,
                    "reference": current if live else None,
                }
            )
    return result(
        f"需复核 {len(edits)} 个讲解片段",
        {"revisit": dict(edits)},
        "rule-impact",
        ["停用与缺失规则不得自动替换。"] if edits else [],
    )


def escalation(d):
    elapsed = integer(d["elapsed"], 0, 525600)
    trace = []
    prev = -1
    next_at = None
    for row in rows(d["ladder"], "at team", "team"):
        minute = integer(row["at"], 0, 525600)
        need(minute > prev, "升级时限必须严格递增")
        prev = minute
        if minute <= elapsed:
            trace.append(row["team"])
        elif next_at is None:
            next_at = minute - elapsed
    need(trace, "首道分派尚未开始")
    return result(
        f"当前建议接手组 {trace[-1]}",
        {"route": trace, "next_in_minutes": next_at},
        "routing",
        ["只试算等待时长，未通知人员。"],
    )


def features():
    return [
        Feature(
            211,
            "业务时点选版",
            "按交易或讲解当日选取适用的制度版本。",
            {
                "as_of": ("核对日期", "2026-06-30"),
                "policies": (
                    "生效日含、失效日不含",
                    [
                        {"id": "V1", "start": "2026-01-01", "until": "2026-07-01"},
                        {"id": "V2", "start": "2026-07-01", "until": "2027-01-01"},
                    ],
                ),
            },
            policy,
            "跨版本日只命中一版，另列空档。",
            "重叠有效期拒绝，断档不推断。",
        ),
        Feature(
            212,
            "经办复核回放",
            "重放提交、退回、重提、复核、撤回和归档记录。",
            {
                "events": (
                    "顺序与岗位代号",
                    [
                        {"seq": 1, "actor": "U1", "action": "submit"},
                        {"seq": 2, "actor": "U2", "action": "approve"},
                        {"seq": 3, "actor": "U3", "action": "archive"},
                    ],
                )
            },
            lifecycle,
            "按有效提交人核对岗位分离，输出状态轨迹。",
            "逆序、越级或自审均拒绝。",
        ),
        Feature(
            213,
            "岗位权限差异",
            "从岗位矩阵比对实际持有的权限集合。",
            {
                "matrix": (
                    "岗位基线",
                    [{"role": "teacher", "allowed": ["view", "quiz"]}],
                ),
                "assignments": (
                    "持有权限",
                    [{"user": "S1", "role": "teacher", "actual": ["view", "export"]}],
                ),
            },
            privileges,
            "缺少和超出的权限分别列出。",
            "未知岗位不能当作空权限。",
        ),
        Feature(
            214,
            "培训记录字段裁剪",
            "白名单抽取并整列遮盖，省略原记录编号和其余字段。",
            {
                "records": (
                    "脱敏记录",
                    [
                        {
                            "id": "R1",
                            "fields": {
                                "channel": "自助",
                                "operator": "样例岗位",
                                "memo": "不带出",
                            },
                        }
                    ],
                ),
                "allow": ("保留字段", ["channel"]),
                "mask": ("遮盖字段", ["operator"]),
            },
            redact,
            "只导出允许字段和遮盖标记，不返回其余字段值。",
            "保留名单和遮盖名单交叉时拒绝。",
        ),
        Feature(
            215,
            "字幕与转写泄漏定位",
            "对用户提供的 OCR、转写、文件名、字幕做去间隔匹配。",
            {
                "terms": ("内部代称", ["internal12"]),
                "frames": (
                    "带帧号文本",
                    [
                        {
                            "frame": 216,
                            "surface": "subtitle",
                            "content": "示例 IN-TERNAL１２",
                        }
                    ],
                ),
            },
            aliases,
            "全半角和分隔符变体命中，结果仅标序号和位置。",
            "过滤后为空的关键词拒绝。",
        ),
        Feature(
            216,
            "逐小时业务积压",
            "按班次、席位、服务时长和到达量推算容量及积压。",
            {
                "workers": ("并行席位", 4),
                "seconds": ("单笔秒数", 300),
                "pending": ("初始积压", 3),
                "hours": ("各小时入队量", [{"arrivals": n} for n in (60, 75, 40, 24)]),
            },
            queue,
            "输出逐小时受理量、剩余积压和峰值。",
            "零服务时间、负数到达量拒绝。",
        ),
        Feature(
            217,
            "留存与冻结分流",
            "分开列示冻结、超期和即将到期的材料。",
            {
                "on": ("盘点日", "2026-03-31"),
                "days": ("预警天数", 7),
                "assets": (
                    "留存末日与冻结",
                    [
                        {"id": "A", "expires": "2026-03-30", "hold": True},
                        {"id": "B", "expires": "2026-04-04", "hold": False},
                    ],
                ),
            },
            expiry,
            "冻结项目不列入处置清单，包含预警最后一天。",
            "含糊的冻结开关拒绝。",
        ),
        Feature(
            218,
            "跨域关系排查",
            "逐边对照原件和派生物所属空间，定位跨空间引用。",
            {
                "assets": (
                    "对象所属空间",
                    [{"id": "X", "tenant": "demo1"}, {"id": "Y", "tenant": "demo2"}],
                ),
                "links": ("引用边", [{"source": "X", "target": "Y"}]),
            },
            perimeter,
            "按关系序号定位跨域事件，不授予读取权。",
            "悬空边和自引用拒绝。",
        ),
        Feature(
            219,
            "制度修订影响清单",
            "把已停用、缺失和版本变化的制度回查到具体镜头。",
            {
                "rules": ("制度现状", [{"id": "SOP1", "revision": 3, "active": True}]),
                "mentions": (
                    "讲解引用",
                    [
                        {"clip": "S3", "rule": "SOP1", "revision": 1},
                        {"clip": "S7", "rule": "SOP2", "revision": 2},
                    ],
                ),
            },
            citations,
            "按片段汇总旧版引用，失效制度不推荐版本。",
            "重复的当前规则编号拒绝。",
        ),
        Feature(
            220,
            "工单升级时限推演",
            "按已等待分钟数回放接手顺序，估算下一次升级时间。",
            {
                "elapsed": ("已等待分钟", 45),
                "ladder": (
                    "升级起点与目标组",
                    [
                        {"at": 0, "team": "ops"},
                        {"at": 30, "team": "review"},
                        {"at": 120, "team": "lead"},
                    ],
                ),
            },
            escalation,
            "恰好达到时限时切换建议接手组。",
            "错序或重复时限拒绝。",
        ),
    ]
