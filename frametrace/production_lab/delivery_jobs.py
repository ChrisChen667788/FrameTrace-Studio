"""231–240 · Plan offline render work. Frames and time use half-open intervals."""

import heapq

from .core import Feature
from .delivery_common import (
    checksum,
    code,
    codes,
    flag,
    integer,
    need,
    result,
    rows,
    sheet,
    text,
)


def graph(entries, keys):
    nodes = {e["id"]: e for e in rows(entries, keys, "id", maximum=300)}
    pred = {}
    children = {k: [] for k in nodes}
    for k, r in nodes.items():
        pred[k] = codes(r["after"], 0, 50)
        for before in pred[k]:
            need(before in nodes, "存在缺失的上游节点")
            children[before].append(k)
    order = []
    degree = {k: len(v) for k, v in pred.items()}
    ready = [k for k, v in degree.items() if not v]
    heapq.heapify(ready)
    while ready:
        k = heapq.heappop(ready)
        order.append(k)
        for child in children[k]:
            degree[child] -= 1
            if not degree[child]:
                heapq.heappush(ready, child)
    need(len(order) == len(nodes), "存在循环依赖")
    return nodes, pred, children, order


def critical(d):
    nodes, pred, children, order = graph(d["jobs"], "id after duration")
    finish = {}
    start = {}
    for k in order:
        start[k] = max((finish[p] for p in pred[k]), default=0)
        finish[k] = start[k] + integer(nodes[k]["duration"], 1, 10**8)
    end = max(finish.values())
    latest = {}
    for k in reversed(order):
        latest[k] = (
            min((latest[ch] for ch in children[k]), default=end) - nodes[k]["duration"]
        )
    schedule = [[k, start[k], finish[k], latest[k] - start[k]] for k in order]
    return result(
        f"不限并发时最短 {end} 秒",
        {
            "seconds": end,
            "critical": [r[0] for r in schedule if r[3] == 0],
            "schedule": schedule,
        },
        "critical-path",
        files={"schedule.csv": sheet(["job", "start", "finish", "slack"], schedule)},
    )


def lanes(d):
    lanes = [(0, i + 1) for i in range(integer(d["machines"], 1, 100))]
    jobs = rows(d["jobs"], "id submitted seconds", "id")
    for r in jobs:
        integer(r["submitted"])
        integer(r["seconds"], 1, 10**8)
    slots = []
    for r in sorted(jobs, key=lambda x: x["submitted"]):
        t, n = heapq.heappop(lanes)
        begin = max(t, r["submitted"])
        end = begin + r["seconds"]
        heapq.heappush(lanes, (end, n))
        slots.append(
            {
                "job": r["id"],
                "machine": n,
                "start": begin,
                "stop": end,
                "wait": begin - r["submitted"],
            }
        )
    longest = max(s["wait"] for s in slots)
    return result(
        f"先到先排，最长等待 {longest} 秒",
        {"assignments": slots, "max_wait": longest},
        "queue-order",
    )


def shards(d):
    f = integer(d["frames"], 1, 10**9)
    n = integer(d["count"], 1, min(f, 500))
    margin = integer(d["handles"], 0, 1000)
    cuts = []
    for i in range(n):
        a, b = f * i // n, f * (i + 1) // n
        left, right = max(0, a - margin), min(f, b + margin)
        cuts.append(
            {
                "id": i + 1,
                "render": [left, right],
                "retain": [a, b],
                "trim": [a - left, right - b],
            }
        )
    total = sum(r["render"][1] - r["render"][0] for r in cuts)
    return result(
        f"净 {f} 帧，带余量 {total} 帧",
        {"slices": cuts, "extra_frames": total - f},
        "shards",
    )


def invalidation(d):
    nodes, pred, _, order = graph(d["stages"], "id after old new")
    reasons = {}
    for k in order:
        r = nodes[k]
        if checksum(r["old"]) != checksum(r["new"]):
            reasons[k] = [k]
        else:
            causes = sorted({a for dep in pred[k] for a in reasons.get(dep, [])})
            if causes:
                reasons[k] = causes
    return result(
        f"需重新生成 {len(reasons)} 个阶段",
        {
            "rebuild": list(reasons),
            "causes": reasons,
            "reusable": [k for k in order if k not in reasons],
        },
        "invalidation",
        ["只对照输入指纹，不代替缓存文件回读。"],
    )


def holes(d):
    total = integer(d["frames"], 1, 10**9)
    cursor = 0
    missing = []
    spans = []
    for r in rows(d["returns"], "id start stop", "id", minimum=0):
        a = integer(r["start"], 0, total - 1)
        spans.append((a, integer(r["stop"], a + 1, total), r["id"]))
    for a, b, _ in sorted(spans):
        need(a >= cursor, "交付帧段重叠")
        if a > cursor:
            missing.append([cursor, a])
        cursor = b
    if cursor < total:
        missing.append([cursor, total])
    count = sum(b - a for a, b in missing)
    return result(
        f"需补 {count} 帧",
        {
            "missing": missing,
            "count": count,
            "join_order": [k for _, _, k in sorted(spans)],
        },
        "holes",
        ["仅核对帧号，真实回片内容需另验。"],
    )


def resources(d):
    tools = set(codes(d["required"]))
    memory = integer(d["vram"], 1, 1000000)
    compatible = []
    rejected = {}
    for r in rows(d["workers"], "id vram tools offline", "id"):
        missing = sorted(tools - set(codes(r["tools"], 0)))
        deficit = max(0, memory - integer(r["vram"]))
        offline = flag(r["offline"])
        if missing or deficit or not offline:
            rejected[r["id"]] = {
                "missing": missing,
                "deficit": deficit,
                "offline": offline,
            }
        else:
            compatible.append(r["id"])
    return result(
        f"{len(compatible)} 个节点静态配置相符",
        {"candidates": compatible, "rejected": rejected},
        "workers",
        ["手填配置不证明实机可用。"],
    )


def migration(d):
    source = integer(d["from_rev"], 1)
    target = integer(d["to_rev"], 1)
    need(source != target, "源和目标版本不能相同")
    registry = {}
    for r in rows(d["steps"], "base forward reverse"):
        b = integer(r["base"], 1)
        need(b not in registry, "迁移路径存在分叉")
        registry[b] = [code(r["forward"]), code(r["reverse"])]
        need(len(set(registry[b])) == 2, "正向与回退动作不能相同")
    lo, hi = sorted([source, target])
    need(
        hi - lo <= len(registry) and all(i in registry for i in range(lo, hi)),
        "迁移路径不连续",
    )
    up = [registry[i][0] for i in range(lo, hi)]
    down = [registry[i][1] for i in reversed(range(lo, hi))]
    if source > target:
        up, down = down, up
    return result(
        f"编排 {len(up)} 个迁移动作",
        {"plan": up, "rollback": down, "executed": False},
        "migration",
        ["仅列动作编号，迁移前按实际环境试还原备份。"],
    )


def volumes(d):
    limit = integer(d["volume_mib"], 1, 10**8)
    items = rows(d["objects"], "id mib", "id")
    for r in items:
        integer(r["mib"], 1, limit)
    parts = []
    for r in sorted(items, key=lambda x: (-x["mib"], x["id"])):
        part = next((x for x in parts if x["free"] >= r["mib"]), None)
        if part is None:
            part = {"free": limit, "items": []}
            parts.append(part)
        part["free"] -= r["mib"]
        part["items"].append(r["id"])
    return result(
        f"预计需要 {len(parts)} 个离线卷",
        {"volumes": parts},
        "volumes",
        ["按可用容量从大到小装箱，预先扣除文件系统及清单开销。"],
    )


def backoff(d):
    t = integer(d["elapsed"])
    delay = integer(d["initial"], 1)
    ceiling = integer(d["ceiling"], delay)
    until = integer(d["deadline"], t)
    state = text(d["state"])
    attempts = integer(d["retries"], 1, 32)
    need(
        state in ("local_io", "ambiguous_order", "no_license", "cancelled"),
        "未定义的重试类型",
    )
    times = []
    if state == "local_io":
        for _ in range(attempts):
            t += delay
            if t > until:
                break
            times.append(t)
            delay = min(delay * 2, ceiling)
    return result(
        f"可安排 {len(times)} 次本地恢复",
        {"at_seconds": times, "retried": False},
        "backoff",
        ["禁止重试，转入人工核对。"] if state != "local_io" else [],
    )


def cleanup(d):
    target = integer(d["need_mib"], 1)
    items = rows(d["cache"], "id mib age pinned owners", "id")
    eligible = []
    for r in items:
        age = integer(r["age"])
        integer(r["mib"], 1)
        owners = codes(r["owners"], 0)
        if not flag(r["pinned"]) and not owners:
            eligible.append((-age, r["id"], r["mib"]))
    reclaimed = 0
    choices = []
    for _, k, n in sorted(eligible):
        if reclaimed >= target:
            break
        reclaimed += n
        choices.append(k)
    return result(
        f"可供复核 {reclaimed} MiB",
        {"review": choices, "shortfall": max(0, target - reclaimed), "removed": False},
        "cache-review",
        ["手填引用关系只供估算，未删除缓存。"],
    )


def features():
    sig = "a" * 64
    return [
        Feature(
            231,
            "关键路径与浮时",
            "从作业依赖求最早开工时间和零浮时关键环节。",
            {
                "jobs": (
                    "任务时长 · 秒",
                    [
                        {"id": "mesh", "duration": 8, "after": []},
                        {"id": "voice", "duration": 4, "after": []},
                        {"id": "render", "duration": 6, "after": ["mesh", "voice"]},
                    ],
                )
            },
            critical,
            "导出最早起止和浮时，分支汇合等待最晚的前驱。",
            "循环和缺失前驱拒绝。",
        ),
        Feature(
            232,
            "并行机位排队",
            "按实际入队时间和空闲时刻安排独立作业。",
            {
                "machines": ("同规格可用节点数", 2),
                "jobs": (
                    "提交秒数与持续时间",
                    [
                        {"id": "A", "submitted": 0, "seconds": 20},
                        {"id": "B", "submitted": 1, "seconds": 12},
                        {"id": "C", "submitted": 4, "seconds": 6},
                    ],
                ),
            },
            lanes,
            "示例 C 分配到第二节点并等待 9 秒。",
            "零节点或零工时拒绝。",
        ),
        Feature(
            233,
            "带余量分帧",
            "为分布式渲染分配均衡净帧区间和两端额外帧。",
            {
                "frames": ("总帧", 181),
                "count": ("分段数", 3),
                "handles": ("每端额外帧", 4),
            },
            shards,
            "净帧连续且不重复，两端不越界。",
            "段数超过总帧数拒绝。",
        ),
        Feature(
            234,
            "缓存失效传导",
            "沿依赖图传播输入指纹变化，列出需重算作业。",
            {
                "stages": (
                    "上游与新旧输入摘要",
                    [
                        {"id": "model", "after": [], "old": sig, "new": "b" * 64},
                        {"id": "voice", "after": [], "old": sig, "new": sig},
                        {"id": "frame", "after": ["model"], "old": sig, "new": sig},
                    ],
                )
            },
            invalidation,
            "模型变更影响画面，不连带独立旁白。",
            "摘要截断或悬空依赖拒绝。",
        ),
        Feature(
            235,
            "回片缺帧区间",
            "合并无序净帧清单，定位头尾与中间缺口。",
            {
                "frames": ("总帧", 100),
                "returns": (
                    "回片起止帧，结束帧不含",
                    [
                        {"id": "B", "start": 55, "stop": 96},
                        {"id": "A", "start": 0, "stop": 50},
                    ],
                ),
            },
            holes,
            "输出 50–55、96–100 两段共 9 帧缺口。",
            "重叠或越界拒绝拼接。",
        ),
        Feature(
            236,
            "隔离节点匹配",
            "按工具、显存与断网能力列出渲染候选和缺项。",
            {
                "required": ("工具代号", ["cycles", "ffmpeg"]),
                "vram": ("所需显存 MiB", 8192),
                "workers": (
                    "节点描述",
                    [
                        {"id": "A", "vram": 4096, "tools": ["cycles"], "offline": True},
                        {
                            "id": "B",
                            "vram": 12288,
                            "tools": ["ffmpeg", "cycles"],
                            "offline": True,
                        },
                    ],
                ),
            },
            resources,
            "缺项逐台列示，只有同时满足三个条件的节点进入候选。",
            "同一节点重复登记拒绝。",
        ),
        Feature(
            237,
            "双向迁移序列",
            "用相邻修订动作清单推导逐步迁移与逆向恢复。",
            {
                "from_rev": ("当前修订", 1),
                "to_rev": ("目标修订", 3),
                "steps": (
                    "每步从 base 至下一修订",
                    [
                        {"base": 1, "forward": "up1", "reverse": "down1"},
                        {"base": 2, "forward": "up2", "reverse": "down2"},
                    ],
                ),
            },
            migration,
            "回退使用逆序反向动作，支持降级预演。",
            "版本跳步或同一步多条路径拒绝。",
        ),
        Feature(
            238,
            "离线素材分卷",
            "按单卷容量排列不可拆分的工程对象。",
            {
                "volume_mib": ("每卷净空间 MiB", 1000),
                "objects": (
                    "对象与占用 MiB",
                    [
                        {"id": "M", "mib": 700},
                        {"id": "T", "mib": 280},
                        {"id": "A", "mib": 400},
                    ],
                ),
            },
            volumes,
            "每个对象分配一次，显示逐卷余量。",
            "单件大于卷容量时报错。",
        ),
        Feature(
            239,
            "断点重试时间窗",
            "按指数退避和绝对截止时刻推演本地读写重试。",
            {
                "elapsed": ("已用秒数", 8),
                "initial": ("首轮退避秒数", 2),
                "ceiling": ("退避上限秒数", 8),
                "deadline": ("截止秒数", 30),
                "retries": ("最多重试数", 6),
                "state": ("故障类别", "local_io"),
            },
            backoff,
            "仅本地读写异常进入计划，截止后不再安排。",
            "订单不明、撤权和取消不允许补单。",
        ),
        Feature(
            240,
            "缓存回收预估",
            "排除锁定和仍有使用方的对象，按最久未用优先列出复核清单。",
            {
                "need_mib": ("目标回收 MiB", 1024),
                "cache": (
                    "年龄天数与引用",
                    [
                        {
                            "id": "A",
                            "mib": 300,
                            "age": 30,
                            "pinned": False,
                            "owners": [],
                        },
                        {
                            "id": "B",
                            "mib": 900,
                            "age": 90,
                            "pinned": False,
                            "owners": ["live"],
                        },
                    ],
                ),
            },
            cleanup,
            "列出可复核项和目标缺额，保持文件不变。",
            "锁定或被引用对象不能进入清理建议。",
        ),
    ]
