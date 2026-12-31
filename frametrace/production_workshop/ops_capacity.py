"""531–540. Resource planning under explicit workload assumptions. No orders."""

import itertools
from collections import defaultdict

from ..production_lab.delivery_common import code, codes, integer, need, rows
from .base import Task
from .ops_table import amount, ceildiv, positive, table


def recording(d):
    out = []
    source = proxy = 0
    for r in rows(d["takes"], "id seconds cameras source_kbps proxy_kbps", "id"):
        seconds = integer(r["seconds"], 1, 86400)
        cameras = integer(r["cameras"], 1, 100)

        multiplier = 125 * seconds * cameras
        raw = integer(r["source_kbps"], 1, 10_000_000) * multiplier
        small = integer(r["proxy_kbps"], 0, 10_000_000) * multiplier
        source += raw
        proxy += small
        need(source + proxy < 2**53, "素材总量过大，请拆分批次")
        out.append((r["id"], seconds, cameras, raw, small))
    return table(
        "capture-space",
        f"源素材 {source} 字节，代理素材 {proxy} 字节",
        "take seconds cameras source_bytes proxy_bytes",
        out,
        source_bytes=source,
        proxy_bytes=proxy,
        warnings=["采用标称平均码率，1 kb/s 为每秒 1000 比特，不含封装及冗余。"],
    )


def exr(d):
    frame = integer(d["width"], 1, 32768) * integer(d["height"], 1, 32768)
    out = []
    size = 0
    for r in rows(d["passes"], "id channels bits samples", "id"):
        need(integer(r["bits"]) in (16, 32), "只支持半精度和单精度通道")
        per = frame * integer(r["channels"], 1, 64) * r["bits"] // 8
        batch = positive(r["samples"]) * per
        size += batch
        need(size < 2**53, "合计过大，请按镜头分别计算")
        out.append((r["id"], per, batch))
    return table(
        "pass-size",
        f"未压缩通道占用 {size} 字节",
        "pass per_frame_bytes stack_bytes",
        out,
        bytes=size,
        warnings=["不含头信息、压缩及深度样本。"],
    )


def copies(d):
    out = []
    t_read = t_check = 0
    read = positive(d["ingest"])
    check = positive(d["verify"])
    for r in rows(d["cards"], "id mib", "id"):
        n = positive(r["mib"])
        start = t_read
        t_read += ceildiv(n, read)
        next_check = max(t_read, t_check)
        t_check = next_check + ceildiv(n, check)
        out.append((r["id"], start, t_read, next_check, t_check))
    return table(
        "ingest-line",
        f"两道独立工序耗时 {t_check} 秒",
        "card read_s read_done_s verify_s verify_done_s",
        out,
        seconds=t_check,
        wait_seconds=sum(r[3] - r[2] for r in out),
    )


def bandwidth(d):
    events = defaultdict(int)
    cap = positive(d["link_mbps"])
    for r in rows(d["sessions"], "id start stop mbps", "id"):
        a = amount(r["start"])
        b = integer(r["stop"], a + 1, 10**8)
        rate = positive(r["mbps"])
        events[a] += rate
        events[b] -= rate
    times = sorted(events)
    out = []
    rate = 0
    for a, b in itertools.pairwise(times):
        rate += events[a]
        out.append((a, b, rate, max(0, rate - cap) * (b - a)))
    dropped = sum(r[-1] for r in out)
    need(dropped < 2**53, "累计超额流量过大")
    return table(
        "playback-load",
        f"在不缓冲假设下超额 {dropped} Mbit",
        "start stop demand_mbps excess_mbit",
        out,
        excess_mbit=dropped,
        peak_mbps=max(r[2] for r in out),
    )


def billing(d):
    cost = positive(d["block_fen"])
    block = positive(d["block_seconds"])
    gap = amount(d["keep_alive"])
    out = []
    requested = 0
    intervals = []
    for r in rows(d["jobs"], "id start stop", "id"):
        a = amount(r["start"])
        b = integer(r["stop"], a + 1, 10**8)
        requested += ceildiv(b - a, block) * cost
        intervals.append((a, b))
    merged = []
    for a, b in sorted(intervals):
        if merged:
            need(a >= merged[-1][1], "单节点作业时间重叠")
        if merged and a - merged[-1][1] <= gap:
            merged[-1] = (merged[-1][0], b)
        else:
            merged.append((a, b))
    for a, b in merged:
        n = ceildiv(b - a, block)
        out.append((a, b, n, cost * n))
    total = sum(r[-1] for r in out)
    need(max(total, requested) < 2**53, "计费合计过大")
    return table(
        "rental-block",
        f"单独起机 {requested} 分，合并起机 {total} 分",
        "start stop blocks fen",
        out,
        separate_fen=requested,
        merged_fen=total,
        saving_fen=requested - total,
    )


def texture(d):
    out = []
    total = 0
    for r in rows(d["maps"], "id width height block bytes mip_levels", "id"):
        w = integer(r["width"], 1, 65536)
        h = integer(r["height"], 1, 65536)
        b = integer(r["block"], 1, 16)
        unit = integer(r["bytes"], 1, 64)
        count = integer(r["mip_levels"], 1, max(w, h).bit_length())
        for level in range(count):
            size = ceildiv(w, b) * ceildiv(h, b) * unit
            total += size
            out.append((r["id"], level, w, h, size))
            w = max(1, w // 2)
            h = max(1, h // 2)
    return table(
        "mip-tiles",
        f"纹理层级块占用 {total} 字节",
        "map level width height bytes",
        out,
        bytes=total,
    )


def purchase(d):
    limit = amount(d["budget_fen"])
    offers = [
        (positive(r["units"]), positive(r["fen"]), r["id"])
        for r in rows(d["offers"], "id units fen", "id", maximum=30)
    ]
    target = integer(d["target"], 1, 10000)
    # Unbounded packages. dp[x] minimises cost for at least x units, then excess.
    dp = [(0, 0, None)]
    for i in range(1, target + 1):
        dp.append(
            min(
                (cost + dp[max(0, i - n)][0], n + dp[max(0, i - n)][1], key)
                for n, cost, key in offers
            )
        )
    current = target
    totals = {k: 0 for _, _, k in offers}
    sizes = {k: n for n, _, k in offers}
    while current > 0:
        key = dp[current][2]
        totals[key] += 1
        current -= sizes[key]
    out = [(k, totals[k], totals[k] * n, totals[k] * cost) for n, cost, k in offers]
    price = dp[-1][0]
    return table(
        "quota-packs",
        f"达到用量的最低模拟费用 {price} 分",
        "pack count units fen",
        out,
        minimum_fen=price,
        extra_units=dp[-1][1] - target,
        over_budget=max(0, price - limit),
        warnings=["按单一服务的可重复叠加套餐试算，不发单。"],
    )


def expiry(d):
    packs = rows(d["packs"], "id left expires", "id")
    credits = {r["id"]: amount(r["left"]) for r in packs}
    order = sorted(packs, key=lambda r: (amount(r["expires"]), r["id"]))
    out = []
    previous = -1
    for r in rows(d["needs"], "id when units", "id"):
        t = amount(r["when"])
        n = positive(r["units"])
        need(t >= previous, "用量事件倒序")
        previous = t
        for p in order:
            if t >= p["expires"]:
                continue
            use = min(n, credits[p["id"]])
            if use:
                credits[p["id"]] -= use
                n -= use
                out.append((r["id"], p["id"], use, 0))
            if not n:
                break
        if n:
            out.append((r["id"], None, 0, n))
    expired = sum(credits[p["id"]] for p in packs if p["expires"] <= previous)
    gap = sum(r[-1] for r in out)
    return table(
        "credit-expiry",
        f"缺口 {gap} 单位，到期未用 {expired} 单位",
        "event pack used gap",
        out,
        gap=gap,
        expired=expired,
    )


def storage(d):
    available = amount(d["free_mib"])
    reserved = amount(d["floor_mib"])
    need(available >= reserved, "起始已低于保留空间")
    out = []
    files = {}
    for r in rows(d["steps"], "id write_mib remove", "id"):
        remove = codes(r["remove"], 0)
        need(set(remove) <= files.keys(), "只能回收尚在目录的前序产物")
        # New result must be fully written before retiring its inputs.
        written = available - amount(r["write_mib"])
        available = written + sum(files.pop(k) for k in remove)
        files[code(r["id"])] = r["write_mib"]
        out.append((r["id"], written, available, max(0, reserved - written)))
    need_extra = max(r[-1] for r in out)
    return table(
        "scratch-watermark",
        f"不中断写入需额外 {need_extra} MiB",
        "id before_delete after_delete short",
        out,
        extra_mib=need_extra,
        first_short=next((r[0] for r in out if r[-1]), None),
    )


def attribution(d):
    jobs = rows(d["shots"], "id weight cost_fen", "id")
    pool = amount(d["pool_fen"])
    total = sum(positive(s["weight"]) for s in jobs)
    out = []
    for s in jobs:
        q, rem = divmod(pool * s["weight"], total)
        out.append([s["id"], amount(s["cost_fen"]), q, rem])
    extra = pool - sum(r[2] for r in out)
    for line in sorted(out, key=lambda r: (-r[-1], r[0]))[:extra]:
        line[2] += 1
    costs = [(key, direct, share, direct + share) for key, direct, share, _ in out]
    return table(
        "shot-cost",
        f"共用费用 {pool} 分已逐镜分摊",
        "shot direct_fen allocated_fen total_fen",
        costs,
        total_fen=sum(r[-1] for r in costs),
    )


def features():
    return [
        Task(
            531,
            "外拍素材空间",
            "按实际拍摄秒数、机位和源片与代理码率换算十进制字节。",
            {
                "takes": (
                    "片段、秒数、机位数、两档 kb/s",
                    [
                        {
                            "id": "S1",
                            "seconds": 60,
                            "cameras": 2,
                            "source_kbps": 40000,
                            "proxy_kbps": 1000,
                        }
                    ],
                )
            },
            recording,
            "源片 600000000 字节，代理 15000000 字节。",
            "零机位或负码率拒绝。",
        ),
        Task(
            532,
            "分层通道空间",
            "按各通道精度和留帧数累计未压缩渲染层容量。",
            {
                "width": ("宽 px", 640),
                "height": ("高 px", 480),
                "passes": (
                    "层、通道、位数与留帧数",
                    [
                        {"id": "rgba", "channels": 4, "bits": 16, "samples": 10},
                        {"id": "depth", "channels": 1, "bits": 32, "samples": 10},
                    ],
                ),
            },
            exr,
            "两层合计 36864000 字节。",
            "非 16 或 32 位拒绝。",
        ),
        Task(
            533,
            "读卡校验流水排程",
            "两台独立设备顺序读卡与校验，后一张可与前一张校验重叠。",
            {
                "ingest": ("读取 MiB/s", 100),
                "verify": ("校验 MiB/s", 50),
                "cards": (
                    "卡号和容量 MiB",
                    [{"id": "A", "mib": 200}, {"id": "B", "mib": 100}],
                ),
            },
            copies,
            "第二张等待 3 秒，8 秒结束。",
            "零带宽拒绝。",
        ),
        Task(
            534,
            "多路回放带宽积分",
            "切分并发播放时间区间，累计超出链路的流量。",
            {
                "link_mbps": ("链路 Mbit/s", 100),
                "sessions": (
                    "起止秒及 Mbit/s",
                    [
                        {"id": "A", "start": 0, "stop": 10, "mbps": 80},
                        {"id": "B", "start": 5, "stop": 15, "mbps": 50},
                    ],
                ),
            },
            bandwidth,
            "峰值 130 Mbit/s，超额 150 Mbit。",
            "倒置区间拒绝。",
        ),
        Task(
            535,
            "租机计费块合并",
            "对比单节点逐任务启停与短空档保留节点的计费差。",
            {
                "block_fen": ("每块分", 20),
                "block_seconds": ("每块秒数", 60),
                "keep_alive": ("保留空档秒数", 10),
                "jobs": (
                    "同节点开始结束秒",
                    [
                        {"id": "A", "start": 0, "stop": 20},
                        {"id": "B", "start": 25, "stop": 45},
                    ],
                ),
            },
            billing,
            "合并节省 20 分。",
            "同节点任务重叠拒绝。",
        ),
        Task(
            536,
            "纹理分级显存",
            "逐级减半计算方形压缩块数量，尾部不足一块仍占一块。",
            {
                "maps": (
                    "尺寸、方块边长、块字节与层级数",
                    [
                        {
                            "id": "base",
                            "width": 9,
                            "height": 8,
                            "block": 4,
                            "bytes": 16,
                            "mip_levels": 4,
                        }
                    ],
                )
            },
            texture,
            "六块加三层各一块，合计 144 字节。",
            "超过完整层级数拒绝。",
        ),
        Task(
            537,
            "离散套餐组合",
            "按可叠加套餐动态规划达到目标用量的最低总价，再比超买量。",
            {
                "budget_fen": ("预算分", 80),
                "target": ("所需单位", 11),
                "offers": (
                    "模拟套餐单位数与单价分",
                    [
                        {"id": "A", "units": 6, "fen": 40},
                        {"id": "B", "units": 10, "fen": 65},
                    ],
                ),
            },
            purchase,
            "两份 A 花费 80 分，比 A 加 B 便宜。",
            "零用量套餐拒绝。",
        ),
        Task(
            538,
            "配额到期消耗顺序",
            "优先消耗较早失效的余额并按事件标出缺口。",
            {
                "packs": (
                    "余量与失效时刻，时刻不含",
                    [
                        {"id": "P", "left": 4, "expires": 10},
                        {"id": "Q", "left": 3, "expires": 20},
                    ],
                ),
                "needs": (
                    "时刻与用量",
                    [
                        {"id": "S1", "when": 9, "units": 2},
                        {"id": "S2", "when": 10, "units": 5},
                    ],
                ),
            },
            expiry,
            "过期未用 2，后续缺 2。",
            "用量事件倒序拒绝。",
        ),
        Task(
            539,
            "临时盘写入峰值",
            "按先写完新结果再回收旧产物的顺序计算最低可用空间。",
            {
                "free_mib": ("起始可用 MiB", 80),
                "floor_mib": ("保留 MiB", 10),
                "steps": (
                    "写入量及写完可移除的编号",
                    [
                        {"id": "A", "write_mib": 50, "remove": []},
                        {"id": "B", "write_mib": 40, "remove": ["A"]},
                    ],
                ),
            },
            storage,
            "写 B 峰值仍缺 20 MiB。",
            "回收不存在或重复回收拒绝。",
        ),
        Task(
            540,
            "共享费用逐镜摊入",
            "按镜头权重分配公共支出、处理分币尾差并合入直接成本。",
            {
                "pool_fen": ("公共费用分", 11),
                "shots": (
                    "镜号、分摊权重及直接分",
                    [
                        {"id": "A", "weight": 1, "cost_fen": 60},
                        {"id": "B", "weight": 2, "cost_fen": 20},
                    ],
                ),
            },
            attribution,
            "A 分摊 4 分，B 分摊 7 分，合计 91 分。",
            "负成本拒绝。",
        ),
    ]
