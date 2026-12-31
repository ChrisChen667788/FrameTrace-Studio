"""381–390. Dry-run capacity, result fencing and project reopen checks."""

import unicodedata
from collections import defaultdict
from fractions import Fraction
from itertools import pairwise

from ..production_lab.delivery_common import (
    checksum,
    flag,
    integer,
    need,
    rows,
    seq,
    text,
)
from .base import Task
from .ops_common import export, identifier, unique


def tariff(d):
    prices = seq(d["prices"], 1, 2000)
    length = integer(d["hours"], 1, len(prices))
    watts = integer(d["watts"], 1, 10**6)
    sums = [0]
    for p in prices:
        sums.append(sums[-1] + integer(p, 0, 10**5))
    table = [
        {
            "start": i,
            "end": i + length,
            "milli_fen": (sums[i + length] - sums[i]) * watts,
        }
        for i in range(len(sums) - length)
    ]
    cost = min(r["milli_fen"] for r in table)
    starts = [r["start"] for r in table if r["milli_fen"] == cost]
    return export(
        "tariff-window",
        f"最低电费估算 {cost / 1000:.3f} 分，{len(starts)} 个并列窗口",
        {"best_starts": starts, "milli_fen": cost, "windows": table},
        "start end milli_fen",
        table,
    )


def permits(d):
    cap = integer(d["capacity"], 1, 100000)
    events = defaultdict(int)
    for r in rows(d["jobs"], "id start end seats", "id"):
        a = integer(r["start"])
        b = integer(r["end"], a + 1)
        seats = integer(r["seats"], 1, 100000)
        events[a] += seats
        events[b] -= seats
    usage = 0
    table = []
    for a, b in pairwise(sorted(events)):
        usage += events[a]
        table.append(
            {"start": a, "end": b, "seats": usage, "short": max(0, usage - cap)}
        )
    peak = max(r["seats"] for r in table)
    return export(
        "seat-pressure",
        f"峰值同时使用 {peak} 席，最多缺 {max(0, peak - cap)} 席",
        {"peak": peak, "intervals": table},
        "start end seats short",
        table,
    )


def leases(d):
    active = {
        r["task"]: integer(r["epoch"], 1)
        for r in rows(d["leases"], "task epoch", "task")
    }
    table = []
    returned = set()
    for r in rows(d["returns"], "id task epoch output", "id", minimum=0):
        task = identifier(r["task"])
        need(task in active, "未知渲染任务")
        epoch = integer(r["epoch"], 1, active[task])
        checksum(r["output"])
        status = "stale"
        if epoch == active[task]:
            unique(returned, task)
            status = "current"
        table.append({"id": r["id"], "task": task, "epoch": epoch, "status": status})
    return export(
        "attempt-epochs",
        f"{len(table) - len(returned)} 份迟到回片应隔离",
        {"pending": sorted(set(active) - returned), "returns": table},
        "id task epoch status",
        table,
    )


def tiles(d):
    w = integer(d["width"], 1, 100000)
    h = integer(d["height"], 1, 100000)
    boxes = rows(d["tiles"], "id x0 y0 x1 y1", "id", maximum=250)
    edges = {0, w}
    for r in boxes:
        integer(r["x1"], integer(r["x0"], 0, w - 1) + 1, w)
        integer(r["y1"], integer(r["y0"], 0, h - 1) + 1, h)
        edges.update((r["x0"], r["x1"]))
    table = []
    for a, b in pairwise(sorted(edges)):
        events = defaultdict(int, {0: 0, h: 0})
        for r in boxes:
            if r["x0"] <= a < r["x1"]:
                events[r["y0"]] += 1
                events[r["y1"]] -= 1
        depth = gap = overlap = 0
        for y, z in pairwise(sorted(events)):
            depth += events[y]
            if not depth:
                gap += (z - y) * (b - a)
            elif depth >= 2:
                overlap += (z - y) * (b - a)
        table.append({"x0": a, "x1": b, "gap": gap, "overlap": overlap})
    gap = sum(r["gap"] for r in table)
    overlap = sum(r["overlap"] for r in table)
    return export(
        "tile-coverage",
        f"漏拼 {gap} 像素，重叠 {overlap} 像素",
        {
            "gap": gap,
            "overlap": overlap,
            "single": w * h - gap - overlap,
            "strips": table,
        },
        "x0 x1 gap overlap",
        table,
    )


def heterogeneous(d):
    n = integer(d["frames"], 1, 10**7)
    speeds = [
        (r["id"], integer(r["ms_per_frame"], 1, 10**8))
        for r in rows(d["workers"], "id ms_per_frame", "id")
    ]
    lo, hi = 0, min(s for _, s in speeds) * n
    while lo < hi:
        mid = (lo + hi) // 2
        if sum(mid // s for _, s in speeds) >= n:
            hi = mid
        else:
            lo = mid + 1
    table = []
    offset = 0
    for name, s in sorted(speeds, key=lambda t: (t[1], t[0])):
        count = min(n - offset, hi // s)
        table.append(
            {
                "worker": name,
                "start": offset,
                "end": offset + count,
                "duration_ms": count * s,
            }
        )
        offset += count
    return export(
        "mixed-workers",
        f"恒速独立帧预计最短用时 {hi} 毫秒",
        {"makespan_ms": hi, "ranges": table},
        "worker start end duration_ms",
        table,
        warnings=["假设各节点同时可用，忽略冷启动和传输。"],
    )


def snapshots(d):
    n = integer(d["frames"], 2, 10**7)
    render = integer(d["frame_ms"], 1, 10**7)
    save = integer(d["save_ms"], 1, 10**7)
    options = seq(d["intervals"], 1, 200)
    seen = set()
    table = []
    estimates = []
    for interval in options:
        unique(seen, integer(interval, 1, n))
        blocks, tail = divmod(n, interval)
        # A single interruption uniformly after completed frames 1..n-1.
        lost = blocks * interval * (interval - 1) // 2 + tail * (tail - 1) // 2
        overhead = ((n - 1) // interval) * save
        extra = overhead + Fraction(lost * render, n - 1)
        estimates.append(extra)
        table.append(
            {
                "interval": interval,
                "save_ms": overhead,
                "mean_redo_ms": round(float(extra - overhead), 4),
                "mean_extra_ms": round(float(extra), 4),
            }
        )
    best = min(estimates)
    return export(
        "save-frequency",
        "按一次均匀中断估算存盘与重算开销",
        {
            "best": [x for x, y in zip(options, estimates) if y == best],
            "options": table,
        },
        "interval save_ms mean_redo_ms mean_extra_ms",
        table,
    )


def drift(d):
    baseline = checksum(d["recipe"])
    observations = defaultdict(dict)
    for r in rows(d["observations"], "run frame recipe pixels"):
        need(checksum(r["recipe"]) == baseline, "渲染配方变化，不能作为重复实验")
        frame = integer(r["frame"])
        run = identifier(r["run"])
        need(run not in observations[frame], "同一轮同帧重复")
        observations[frame][run] = checksum(r["pixels"])
    expected = integer(d["runs"], 2, 50)
    need(
        len({k for group in observations.values() for k in group}) <= expected,
        "轮次超额",
    )
    table = [
        {"frame": k, "missing": expected - len(v), "variants": len(set(v.values()))}
        for k, v in sorted(observations.items())
    ]
    return export(
        "frame-drift",
        f"{sum(r['variants'] > 1 for r in table)} 帧存在跨轮像素差异",
        {"frames": table},
        "frame missing variants",
        table,
    )


def names(d):
    seen = defaultdict(list)
    for r in rows(d["entries"], "id name", "id"):
        name = text(r["name"], 200)
        need(
            not any(c in name for c in "/\\:\n\t") and name.rstrip(". "),
            "请仅输入文件名",
        )
        normalized = unicodedata.normalize("NFC", name.casefold()).rstrip(". ")
        seen[normalized].append(r["id"])
    table = [
        {"group": i, "ids": " ".join(ids)}
        for i, ids in enumerate((v for v in seen.values() if len(v) > 1), 1)
    ]
    return export(
        "file-collisions",
        f"{len(table)} 组重名风险，迁移前请另行命名",
        {"collisions": table},
        "group ids",
        table,
    )


def relink(d):
    available = defaultdict(list)
    for r in rows(d["pool"], "id digest allowed", "id", minimum=0):
        h = checksum(r["digest"])
        if flag(r["allowed"]):
            available[h].append(r["id"])
    table = []
    for r in rows(d["links"], "id digest", "id"):
        matches = available[checksum(r["digest"])]
        state = (
            "missing"
            if not matches
            else ("ambiguous" if len(matches) > 1 else "candidate")
        )
        table.append(
            {
                "link": r["id"],
                "state": state,
                "count": len(matches),
                "candidate": matches[0] if len(matches) == 1 else None,
            }
        )
    count = sum(v["candidate"] is not None for v in table)
    return export(
        "relink-plan",
        f"{count} 处引用有唯一许可候选",
        {"links": table},
        "link state count candidate",
        table,
        warnings=["许可为输入声明，不读取本机路径或改写链接。"],
    )


def dependencies(d):
    installed = {
        r["name"]: (identifier(r["version"]), checksum(r["digest"]))
        for r in rows(d["installed"], "name version digest", "name", minimum=0)
    }
    table = []
    for r in rows(d["required"], "name version digest", "name"):
        wanted = identifier(r["version"]), checksum(r["digest"])
        found = installed.get(r["name"])
        if not found:
            state = "missing"
        elif wanted[0] != found[0]:
            state = "version"
        elif wanted[1] != found[1]:
            state = "binary"
        else:
            state = "same"
        table.append(
            {
                "name": r["name"],
                "expected": wanted[0],
                "actual": found[0] if found else None,
                "state": state,
            }
        )
    blocked = [r["name"] for r in table if r["state"] != "same"]
    return export(
        "plugin-lock",
        f"{len(blocked)} 项依赖需复开前处理",
        {"blocked": blocked, "checks": table},
        "name expected actual state",
        table,
    )


def features():
    return [
        Task(
            381,
            "分时电费排窗",
            "给固定功率的连续渲染寻找估算电费最低的完整时段。",
            {
                "prices": ("逐小时电价，分每千瓦时", [60, 25, 30, 70]),
                "hours": ("连续小时", 2),
                "watts": ("瓦数", 1500),
            },
            tariff,
            "按 0 起算，最低时段从 1 开始。",
            "时段不足或电价为负拒绝。",
        ),
        Task(
            382,
            "渲染许可并发峰值",
            "按作业同时占用的授权席位量列出超配区间。",
            {
                "capacity": ("可用席位", 3),
                "jobs": (
                    "分钟区间，结束不含",
                    [
                        {"id": "A", "start": 0, "end": 10, "seats": 2},
                        {"id": "B", "start": 5, "end": 20, "seats": 2},
                    ],
                ),
            },
            permits,
            "第 5 至 10 分钟缺 1 席。",
            "零时长或负席位拒绝。",
        ),
        Task(
            383,
            "迟到回片隔离",
            "用当前领取轮次筛出已重新分派任务的旧结果。",
            {
                "leases": ("当前轮次", [{"task": "T", "epoch": 2}]),
                "returns": (
                    "回片及输出摘要",
                    [{"id": "R", "task": "T", "epoch": 1, "output": "a" * 64}],
                ),
            },
            leases,
            "旧轮次不抵扣待回任务。",
            "未来轮次或重复当前回片拒绝。",
        ),
        Task(
            384,
            "分块拼图覆盖",
            "扫描二维半开矩形，分别计算漏拼和重复覆盖的像素。",
            {
                "width": ("画幅宽", 100),
                "height": ("画幅高", 50),
                "tiles": (
                    "净交付矩形",
                    [
                        {"id": "A", "x0": 0, "y0": 0, "x1": 60, "y1": 50},
                        {"id": "B", "x0": 50, "y0": 0, "x1": 90, "y1": 50},
                    ],
                ),
            },
            tiles,
            "示例漏拼和重叠各 500 像素。",
            "矩形越界拒绝。",
        ),
        Task(
            385,
            "异速节点分帧",
            "按实测单帧耗时二分最短完工时刻，分配连续整帧。",
            {
                "frames": ("总帧数", 10),
                "workers": (
                    "节点单帧毫秒",
                    [{"id": "A", "ms_per_frame": 10}, {"id": "B", "ms_per_frame": 20}],
                ),
            },
            heterogeneous,
            "示例各分 7 和 3 帧，共 70 毫秒。",
            "节点重复或单帧耗时为零拒绝。",
        ),
        Task(
            386,
            "断点存盘频率",
            "中断点均匀分布在相邻帧之间，比较存盘开销与平均重算量。",
            {
                "frames": ("总帧数", 10),
                "frame_ms": ("每帧耗时毫秒", 100),
                "save_ms": ("存盘毫秒", 50),
                "intervals": ("备选存盘间隔帧", [1, 2, 5, 10]),
            },
            snapshots,
            "末帧无需存断点，按精确分数比较成本。",
            "重复间隔或间隔超过总帧数拒绝。",
        ),
        Task(
            387,
            "重复渲染漂移",
            "同一配方跨轮比较指定帧像素摘要，分别报告缺轮和差异。",
            {
                "recipe": ("配方摘要", "a" * 64),
                "runs": ("预期轮次", 2),
                "observations": (
                    "各轮逐帧摘要",
                    [
                        {
                            "run": "R1",
                            "frame": 7,
                            "recipe": "a" * 64,
                            "pixels": "b" * 64,
                        },
                        {
                            "run": "R2",
                            "frame": 7,
                            "recipe": "a" * 64,
                            "pixels": "c" * 64,
                        },
                    ],
                ),
            },
            drift,
            "第 7 帧有两种像素结果。",
            "混入不同配方拒绝。",
        ),
        Task(
            388,
            "复开文件名碰撞",
            "按大小写折叠、Unicode NFC 和尾点消除模拟迁移重名。",
            {
                "entries": (
                    "同目录基名与编号",
                    [
                        {"id": "F1", "name": "Shot.PNG"},
                        {"id": "F2", "name": "shot.png."},
                    ],
                )
            },
            names,
            "仅输出冲突编号，原文件不改名。",
            "路径或空基名拒绝。",
        ),
        Task(
            389,
            "断链候选匹配",
            "按内容摘要和许可声明找回断链素材，有歧义时不指派。",
            {
                "links": ("原工程引用", [{"id": "R", "digest": "a" * 64}]),
                "pool": (
                    "可选原件",
                    [
                        {"id": "A", "digest": "a" * 64, "allowed": False},
                        {"id": "B", "digest": "a" * 64, "allowed": True},
                    ],
                ),
            },
            relink,
            "仅允许 B 作为候选。",
            "摘要格式错误或非布尔许可拒绝。",
        ),
        Task(
            390,
            "复开插件锁定核对",
            "核对依赖版本和文件摘要，发现同版本不同构建。",
            {
                "required": (
                    "工程锁定项",
                    [{"name": "fx", "version": "1.1", "digest": "a" * 64}],
                ),
                "installed": (
                    "本地盘点",
                    [{"name": "fx", "version": "1.1", "digest": "b" * 64}],
                ),
            },
            dependencies,
            "同版不同摘要标记 binary。",
            "同名组件多行拒绝。",
        ),
    ]
