"""241–250 · Trace file changes, rights, custody and open acceptance gaps."""

from collections import defaultdict
from difflib import unified_diff

from .core import Feature
from .delivery_common import (
    checksum,
    code,
    codes,
    day,
    digest,
    encoded,
    flag,
    integer,
    need,
    result,
    rows,
    sheet,
    text,
)
from .delivery_jobs import graph


def inventory(d):
    def index(items):
        return {
            r["id"]: checksum(r["sha"]) for r in rows(items, "id sha", "id", minimum=0)
        }

    a = index(d["previous"])
    b = index(d["current"])
    need(a or b, "缺少版本清单")
    changed = sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
    removed = sorted(a.keys() - b.keys())
    added = sorted(b.keys() - a.keys())
    return result(
        f"新增 {len(added)}，移除 {len(removed)}，替换 {len(changed)}",
        {"added": added, "removed": removed, "changed": changed},
        "manifest-diff",
    )


def script_diff(d):
    old, new = (
        text(d[k], 16000).splitlines(keepends=True) for k in ("before", "after")
    )
    need(max(len(old), len(new)) <= 500, "每版限 500 行")
    patch = list(unified_diff(old, new, fromfile="before", tofile="after", n=2))
    report = {
        "hunks": sum(x.startswith("@@ ") for x in patch),
        "added": sum(x.startswith("+") for x in patch[2:]),
        "removed": sum(x.startswith("-") for x in patch[2:]),
    }
    return result(
        f"检测出 {report['hunks']} 个改动区间",
        report,
        "script-diff",
        files={
            "changes.txt": "".join(
                x if x.endswith("\n") else x + "\n" for x in patch
            ).encode()
        }
        if patch
        else {},
    )


def text_receipt(d):
    expected = {
        r["id"]: checksum(r["sha"]) for r in rows(d["expected"], "id sha", "id")
    }
    got = {
        r["id"]: digest(text_exact(r["content"]))
        for r in rows(d["received"], "id content", "id", minimum=0)
    }
    invalid = sorted(k for k in expected.keys() & got.keys() if expected[k] != got[k])
    lost = sorted(expected.keys() - got.keys())
    extras = sorted(got.keys() - expected.keys())
    return result(
        f"文本替换 {len(invalid)}，缺件 {len(lost)}，额外 {len(extras)}",
        {"mismatch": invalid, "missing": lost, "unexpected": extras, "sha256": got},
        "text-receipt",
        ["按粘贴后的 UTF-8 原样字节核对，原始文件与对照表可信度需另验。"],
    )


def text_exact(v):
    need(type(v) is str and 0 < len(v) <= 16000, "单份文本限 1 至 16000 字")
    return v.encode()


def rights(d):
    on = day(d["on"])
    purpose = code(d["purpose"])
    nodes, pred, _, order = graph(d["materials"], "id after revoked expires scopes")
    holds = {}
    for k in order:
        r = nodes[k]
        issues = []
        if flag(r["revoked"]):
            issues.append("withdrawn")
        if day(r["expires"]) < on:
            issues.append("expired")
        if purpose not in codes(r["scopes"], 0, 50):
            issues.append("scope")
        parent = [p for p in pred[k] if p in holds]
        if issues or parent:
            holds[k] = {"own": issues, "via": parent}
    return result(
        f"{len(holds)} 份材料需要隔离复核",
        {"hold": holds, "release_approved": False},
        "rights-impact",
        ["仅比对声明，原授权、主体及撤回时间需另行核实。"],
    )


def returns(d):
    sent = {
        r["id"]: (code(r["recipient"]), checksum(r["sha"]))
        for r in rows(d["issued"], "id recipient sha", "id")
    }
    done = set()
    for r in rows(d["responses"], "id recipient sha action", "id", minimum=0):
        need(
            sent.get(r["id"]) == (code(r["recipient"]), checksum(r["sha"])),
            "错件、错人或未登记副本",
        )
        need(r["action"] in ("acknowledged", "removed"), "回执类型不正确")
        if r["action"] == "removed":
            done.add(r["id"])
    pending = sorted(sent.keys() - done)
    return result(
        f"仍待回收确认 {len(pending)} 份副本",
        {"follow_up": pending, "removal_claimed": sorted(done)},
        "recall",
        ["回执声明无法证明远端已删除，未向外发送通知。"],
    )


def subtitles(d):
    master = rows(d["scenes"], "id start stop", "id")
    variants = rows(d["subtitles"], "id start stop", "id", minimum=0)

    def span(r):
        start = integer(r["start"])
        return start, integer(r["stop"], start + 1)

    base = {r["id"]: span(r) for r in master}
    local = {r["id"]: span(r) for r in variants}
    need(set(local) <= set(base), "字幕引用的镜头不存在")
    deviations = []
    for k, (a, b) in base.items():
        if k in local and (a, b) != local[k]:
            x, y = local[k]
            deviations.append([k, x - a, y - b])
    missing = sorted(base.keys() - local.keys())
    return result(
        f"{len(deviations)} 处起止偏移，缺少 {len(missing)} 条",
        {"shift": deviations, "missing": missing},
        "subtitle-audit",
        files={"offsets.csv": sheet(["id", "in_delta", "out_delta"], deviations)},
    )


def duplicate(d):
    sizes = {}
    used = 0
    objects = defaultdict(list)
    for r in rows(d["objects"], "id sha bytes", "id"):
        sha = checksum(r["sha"])
        size = integer(r["bytes"], 1)
        need(
            sha not in sizes or sizes[sha] == size, "相同摘要却有不同字节数，请回读原件"
        )
        sizes[sha] = size
        used += size
        objects[sha].append(r["id"])
    redundant = used - sum(sizes.values())
    return result(
        f"理论可去重 {redundant} 字节",
        {"shared": [v for v in objects.values() if len(v) > 1], "redundant": redundant},
        "duplicates",
        ["不合并权限、不删除文件。"],
    )


def checkpoints(d):
    expected = integer(d["initial_rev"], 1)
    head = checksum(d["initial_sha"])
    chain = []
    for r in rows(d["events"], "id rev before after action", "id"):
        need(
            integer(r["rev"], 2) == expected + 1 and checksum(r["before"]) == head,
            "断链或使用旧基线",
        )
        action = code(r["action"])
        next_sha = checksum(r["after"])
        need(head != next_sha, "内容摘要没有变化")
        head = next_sha
        expected += 1
        chain.append(
            {"id": r["id"], "action": action, "sha": head, "revision": expected}
        )
    return result(
        f"变更记录连续至 R{expected}",
        {"head": head, "history": chain, "trail": digest(encoded(chain))},
        "revision-trail",
        ["只核对相邻记录一致性，未验证签名和原件。"],
    )


def divergence(d):
    for value in (d["base"], d["local"], d["remote"]):
        need(
            type(value) is dict and 0 < len(value) <= 200,
            "每版限 1 至 200 个字符串字段",
        )
        for k, v in value.items():
            code(k)
            text(v, 500)
    base, local, remote = d["base"], d["local"], d["remote"]
    need(base.keys() == local.keys() == remote.keys(), "字段集合改变，不能自动对照")
    independent = {}
    conflicts = []
    for k, v in base.items():
        left, right = local[k], remote[k]
        if left != v and right != v and left != right:
            conflicts.append(k)
        elif left != v or right != v:
            independent[k] = right if left == v else left
    return result(
        f"三方对照有 {len(conflicts)} 处冲突",
        {"conflicts": sorted(conflicts), "proposals": independent, "applied": False},
        "three-way",
        ["仅输出候选修改，冲突字段未合并。"],
    )


def ledger(d):
    expected = codes(d["targets"], maximum=250)
    slots = codes(d["categories"], maximum=30)
    seen = {}
    for r in rows(d["submitted"], "target category sha", minimum=0, maximum=7500):
        key = (code(r["target"]), code(r["category"]))
        need(
            key[0] in expected and key[1] in slots and key not in seen,
            "重复或未登记的验收位置",
        )
        seen[key] = checksum(r["sha"])
    need(len(set(seen.values())) == len(seen), "不同验收位置不得复用同一证明")
    missing = [[k, c] for k in expected for c in slots if (k, c) not in seen]
    return result(
        f"未提交 {len(missing)} 份，已登记 {len(seen)} 份，未签收",
        {
            "open": len(missing),
            "listed": len(seen),
            "verified": 0,
            "independent_acceptance": False,
        },
        "evidence-index",
        ["仅盘点材料摘要。未核查独立原件、评审人或签字。"],
        {"missing.csv": sheet(["target", "category"], missing)},
    )


def features():
    a, b, c = "a" * 64, "b" * 64, "c" * 64
    record = {"id": "A", "sha": a}
    return [
        Feature(
            241,
            "版本交付物差分",
            "对照两个修订内的对象编号和摘要。",
            {
                "previous": ("前版清单", [record, {"id": "B", "sha": b}]),
                "current": ("本版清单", [{"id": "A", "sha": c}, {"id": "C", "sha": b}]),
            },
            inventory,
            "编号不变摘要改变单列为替换，新增移除分别统计。",
            "一版中存在重复编号拒绝。",
        ),
        Feature(
            242,
            "讲稿逐行改动稿",
            "对照两版脱敏讲稿，导出含上下文的可读差异稿。",
            {
                "before": ("前版讲稿", "第一镜，设备概览。\n第二镜，结构。"),
                "after": (
                    "本版讲稿",
                    "第一镜，设备概览。\n第二镜，剖面结构。\n第三镜，运动。",
                ),
            },
            script_diff,
            "输出上下文及增删行数，相同讲稿不生成差异文件。",
            "任一版超过 500 行拒绝。",
        ),
        Feature(
            243,
            "文本原件回读",
            "在本机按 UTF-8 实际字节核对讲稿和字幕内容。",
            {
                "expected": (
                    "预期文本清单",
                    [{"id": "S1", "sha": digest("结构剖面".encode())}],
                ),
                "received": ("实际文本内容", [{"id": "S1", "content": "结构剖面"}]),
            },
            text_receipt,
            "将改动、缺少和未登记内容分开列出。",
            "尾部空格、换行差异不能视作相同。",
        ),
        Feature(
            244,
            "授权撤回传导",
            "按日期和用途检查全部上游素材，追踪受影响派生件。",
            {
                "on": ("使用日期", "2026-01-20"),
                "purpose": ("用途编号", "internal"),
                "materials": (
                    "授权与上游引用",
                    [
                        {
                            "id": "M",
                            "after": [],
                            "revoked": True,
                            "expires": "2026-12-31",
                            "scopes": ["internal"],
                        },
                        {
                            "id": "S",
                            "after": ["M"],
                            "revoked": False,
                            "expires": "2026-12-31",
                            "scopes": ["internal"],
                        },
                    ],
                ),
            },
            rights,
            "即便派生件本身有效，也列出已撤回的上游。",
            "用途缺失、过期或上游未知不得放行。",
        ),
        Feature(
            245,
            "已发副本回收跟踪",
            "逐份核对接收岗位、文件摘要和回收声明。",
            {
                "issued": ("已发副本", [{"id": "D1", "recipient": "R1", "sha": a}]),
                "responses": (
                    "回执",
                    [
                        {
                            "id": "D1",
                            "recipient": "R1",
                            "sha": a,
                            "action": "acknowledged",
                        }
                    ],
                ),
            },
            returns,
            "签收通知不等于移除副本，仍列入待跟进。",
            "错人、错件或重复回执拒绝。",
        ),
        Feature(
            246,
            "分语种交付时窗差异",
            "核对逐镜字幕交付清单与母版镜头帧段。",
            {
                "scenes": (
                    "母版镜头",
                    [
                        {"id": "S1", "start": 0, "stop": 50},
                        {"id": "S2", "start": 50, "stop": 100},
                    ],
                ),
                "subtitles": ("对应字幕帧段", [{"id": "S1", "start": 2, "stop": 49}]),
            },
            subtitles,
            "起止误差带方向，漏译另列。",
            "无对应镜头或负帧拒绝。",
        ),
        Feature(
            247,
            "跨包重复原件索引",
            "按摘要聚合多个包中的原件，计算重复占用。",
            {
                "objects": (
                    "对象大小与摘要",
                    [
                        {"id": "A", "sha": a, "bytes": 32000},
                        {"id": "B", "sha": a, "bytes": 32000},
                        {"id": "C", "sha": c, "bytes": 600},
                    ],
                )
            },
            duplicate,
            "仅计每个摘要的额外副本空间，保留原关联。",
            "同摘要不同长度拦截。",
        ),
        Feature(
            248,
            "修订链连续性",
            "从指定原始修订逐步核对变更前后的摘要。",
            {
                "initial_rev": ("起始修订", 1),
                "initial_sha": ("起始摘要", a),
                "events": (
                    "变更顺序",
                    [
                        {
                            "id": "E1",
                            "rev": 2,
                            "before": a,
                            "after": b,
                            "action": "retake",
                        },
                        {
                            "id": "E2",
                            "rev": 3,
                            "before": b,
                            "after": c,
                            "action": "regrade",
                        },
                    ],
                ),
            },
            checkpoints,
            "输出当前摘要与完整修订轨迹。",
            "跳号、旧基线或内容未变的事件拒绝。",
        ),
        Feature(
            249,
            "双端改稿冲突定位",
            "将两地修改分别对照公共基线，保留无冲突的修改建议。",
            {
                "base": ("共同版本", {"S1": "开场", "S2": "结构"}),
                "local": ("本地稿", {"S1": "全景", "S2": "结构"}),
                "remote": ("接手稿", {"S1": "近景", "S2": "剖面"}),
            },
            divergence,
            "双端不同改写仅标冲突，单边改动输出建议。",
            "字段集合漂移时停止合并。",
        ),
        Feature(
            250,
            "独立材料缺项矩阵",
            "按目标和证据种类生成待收原件清单。",
            {
                "targets": ("目标编号", ["T1", "T2"]),
                "categories": ("材料种类", ["baseline", "rollback", "operator"]),
                "submitted": (
                    "已登记指纹",
                    [{"target": "T1", "category": "baseline", "sha": a}],
                ),
            },
            ledger,
            "列出未登记组合并导出 CSV，即使全部登记也不自动签收。",
            "同份证据复用到不同位置拒绝。",
        ),
    ]
