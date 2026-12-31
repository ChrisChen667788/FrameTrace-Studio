"""521–530. No adoption. Host owns originals. Reviewer tasks accept anonymous data only."""

from collections import Counter
from copy import deepcopy
from itertools import combinations
from statistics import median

from PIL import Image, ImageChops, ImageStat

from ..art_review.scene import SLOTS, WEIGHTS, as_png
from ..production_lab.delivery_common import (
    code,
    codes,
    day,
    fields,
    integer,
    need,
    rows,
    seq,
)
from ..production_lab.delivery_panel import make_scene
from ..production_plus import ops_panel
from ..production_plus.ops_common import ratio, unique
from .base import Task
from .ops_table import table


def review(name, title, columns, data, *, bind, **extra):
    return table(
        name,
        title,
        columns,
        data,
        **extra,
        batch=bind,
        keep_original=True,
        adopted=False,
        warnings=[
            "只用于本地诊断。匿名批次不能证明许可与身份真实，主持人须单独复核原件。无自动采纳或发布。"
        ],
    )


def host(d):
    # Never compute a partial score when a supplier's image or permissions are missing.
    pack, images = ops_panel.intake(d)
    need(pack is not None, "三家同题图和许可未齐，不进入比较")
    return pack["batch"], images


def color_patch(d):
    key, images = host(d)
    expected = tuple(integer(v, 0, 255) for v in seq(d["rgb"], 3, 3))
    x, y, w, h = seq(d["box"], 4, 4)
    width, height = images["A"].size
    integer(w, 1, width - integer(x, 0, width - 1))
    integer(h, 1, height - integer(y, 0, height - 1))
    threshold = integer(d["tolerance"], 0, 255)
    target = Image.new("RGB", (w, h), expected)
    out = []
    files = {}
    for slot in SLOTS:
        region = images[slot].crop((x, y, x + w, y + h))
        diff = ImageChops.difference(region, target)
        r, g, b = diff.split()
        peak = ImageChops.lighter(ImageChops.lighter(r, g), b)
        mask = peak.point(lambda value: 255 if value > threshold else 0)
        files[f"{slot}-delta.png"] = as_png(mask)
        out.append(
            (
                slot,
                round(sum(ImageStat.Stat(diff).mean) / 3, 4),
                peak.getextrema()[1],
                mask.histogram()[255],
            )
        )
    return review(
        "patch-delta",
        "三张同位色块逐通道比对，白色标出超差像素",
        "slot mean_absolute peak outside",
        out,
        bind=key,
        files=files,
        area=w * h,
    )


def exposure(d):
    key, images = host(d)
    low = integer(d["low"], 0, 254)
    high = integer(d["high"], low + 1, 255)
    out = []
    for s in SLOTS:
        image = images[s].convert("L")
        counts = image.histogram()
        dark = sum(counts[: low + 1])
        bright = sum(counts[high:])
        out.append((s, dark, bright, ratio(dark + bright, sum(counts))))
    return review(
        "tonal-clipping",
        "按 8 位灰度检查暗部与高光占比",
        "slot dark bright fraction",
        out,
        bind=key,
    )


def frame_loss(d):
    key, images = host(d)
    w, h = images["A"].size
    x, y = seq(d["aspect"], 2, 2)
    integer(x, 1, 4096)
    integer(y, 1, 4096)
    width, height = min(w, h * x // y), min(h, w * y // x)
    need(width and height, "目标比例下有效区域不足一个像素")
    left = (w - width) // 2
    top = (h - height) // 2
    out = []
    for r in rows(d["zones"], "slot id box"):
        need(r["slot"] in SLOTS, "匿名图签不符")
        a, b, u, v = seq(r["box"], 4, 4)
        integer(u, 1, w - integer(a, 0, w - 1))
        integer(v, 1, h - integer(b, 0, h - 1))
        keep = max(0, min(a + u, left + width) - max(a, left)) * max(
            0, min(b + v, top + height) - max(b, top)
        )
        out.append((r["slot"], r["id"], keep, u * v - keep))
    seen = set()
    for r in out:
        unique(seen, (r[0], code(r[1])))
    need({r[0] for r in out} == set(SLOTS), "每张图至少标记一个保护框")
    need(
        all(
            {r[1] for r in out if r[0] == s} == {r[1] for r in out if r[0] == "A"}
            for s in SLOTS
        ),
        "三张图须标注同一组部件",
    )
    files = {
        s + "-crop.png": as_png(images[s].crop((left, top, left + width, top + height)))
        for s in SLOTS
    }
    lost = sum(bool(r[-1]) for r in out)
    return review(
        "crop-risk",
        f"中心裁切将损及 {lost} 个标记框",
        "slot id kept_px lost_px",
        out,
        bind=key,
        files=files,
        rect=[left, top, width, height],
        affected=lost,
    )


def panel(d):
    votes, missing = ops_panel.votes(d)
    need(not missing, "应到席位未齐，只保留原稿")
    return {r["seat"]: row for r, row in zip(d["ballots"], votes, strict=True)}


def order_balance(d):
    votes = panel(d)
    seen = set()
    by_pos = [[] for _ in range(3)]
    for r in rows(
        d["orders"], "batch seat order", minimum=len(votes), maximum=len(votes)
    ):
        need(r["batch"] == d["pack"]["batch"], "图序批次不一致")
        seat = integer(r["seat"], 1, len(votes))
        unique(seen, seat)
        order = codes(r["order"], 3, 3)
        need(set(order) == set(SLOTS), "图序必须含三张匿名图")
        for i, slot in enumerate(order):
            by_pos[i].append((slot, votes[seat][3][slot]["score"]))
    out = []
    for j, observations in enumerate(by_pos, 1):
        counts = Counter(s for s, _ in observations)
        out.append(
            (
                j,
                counts["A"],
                counts["B"],
                counts["C"],
                round(sum(score for _, score in observations) / len(observations), 4),
            )
        )
    return review(
        "position-exposure",
        "按呈现位置统计实看图签和平均分，不能据此推断因果",
        "position A B C mean",
        out,
        bind=d["pack"]["batch"],
        balanced=all(r[1] == r[2] == r[3] for r in out),
    )


def outliers(d):
    seats = panel(d)
    cut = integer(d["difference"], 1, 100)
    out = []
    for slot in SLOTS:
        for field in WEIGHTS:
            group = {s: row[0][slot][field] for s, row in seats.items()}
            pivot = median(group.values())
            for seat, number in sorted(group.items()):
                if abs(number - pivot) >= cut:
                    out.append((slot, field, seat, number, pivot, number - pivot))
    return review(
        "seat-outliers",
        f"偏离中位数至少 {cut} 分的评分共 {len(out)} 条",
        "slot dimension seat score median delta",
        out,
        bind=d["pack"]["batch"],
        flagged=len(out),
    )


def consensus(d):
    seats = panel(d)
    out = []
    for a, b in combinations(sorted(seats), 2):
        x = [seats[a][3][s]["eligible"] for s in SLOTS]
        y = [seats[b][3][s]["eligible"] for s in SLOTS]
        same = sum(i == j for i, j in zip(x, y, strict=True))
        expected = sum(x) * sum(y) + (3 - sum(x)) * (3 - sum(y))
        out.append((a, b, same, 3 - same, ratio(3 * same - expected, 9 - expected)))
    return review(
        "gate-agreement",
        "逐对核对工程门槛通过与否，同一常量判断不报告 κ",
        "seat_1 seat_2 agree disagree kappa",
        out,
        bind=d["pack"]["batch"],
        undefined=sum(r[-1] is None for r in out),
    )


def veto(d):
    seats = panel(d)
    out = []
    for s in SLOTS:
        technical = [k for k, v in sorted(seats.items()) if v[0][s]["fidelity"] < 80]
        overall = [k for k, v in sorted(seats.items()) if v[3][s]["score"] < 70]
        failed = set(technical + overall)
        out.append((s, len(technical), len(overall), len(failed), len(failed) == 1))
    return review(
        "gate-fragility",
        "列出各图未达工程保真或总分门槛的席位数，提醒单席分歧",
        "slot fidelity_fail total_fail distinct_fail single",
        out,
        bind=d["pack"]["batch"],
        single=sum(r[-1] for r in out),
    )


def revisions(d):
    first = panel(d)
    after = panel(fields(d["again"], "pack expected ballots"))
    need(
        d["again"]["pack"] == d["pack"] and first.keys() == after.keys(),
        "复评必须保持图签、批次与席位一致",
    )
    out = []
    for seat in sorted(first):
        for s in SLOTS:
            a = first[seat][3][s]
            b = after[seat][3][s]
            out.append(
                (
                    seat,
                    s,
                    a["score"],
                    b["score"],
                    round(b["score"] - a["score"], 2),
                    a["eligible"] != b["eligible"],
                )
            )
    flips = sum(r[-1] for r in out)
    return review(
        "rescore-delta",
        f"同图复评有 {flips} 条门槛结论改变",
        "seat slot old new delta gate_changed",
        out,
        bind=d["pack"]["batch"],
        flips=flips,
    )


def marked(d):
    seats = panel(d)
    out = []
    severe = set()
    seen = set()
    for r in rows(d["flags"], "seat batch slot level area", minimum=0):
        seat = integer(r["seat"], 1, len(seats))
        need(
            r["batch"] == d["pack"]["batch"] and r["slot"] in SLOTS,
            "缺陷与匿名批次不符",
        )
        need(
            r["level"] in ("note", "block")
            and r["area"] in ("dimension", "mark", "joint", "shape"),
            "未知缺陷等级或区域",
        )
        unique(seen, (seat, r["slot"], r["area"]))
        if r["level"] == "block":
            severe.add(r["slot"])
            out.append(
                (seat, r["slot"], r["area"], seats[seat][3][r["slot"]]["eligible"])
            )
    return review(
        "defect-veto",
        f"有 {len(severe)} 张出现阻断缺陷，即使评分达标也须复核",
        "seat slot area scored_eligible",
        out,
        bind=d["pack"]["batch"],
        blocked=sorted(severe),
        conflicts=sum(r[-1] for r in out),
    )


def service_window(d):
    key, _ = host(d)
    scene = make_scene(d["scene"])
    need(
        not any(
            r["blocked"]
            for r in ops_panel.permission_rows(d, scene, ("review", "edit", "publish"))
        ),
        "发布用途未获三方许可",
    )
    until = day(d["until"])
    start = day(d["as_of"])
    need(until >= start, "计划使用结束日期过早")
    latest = min(day(v["until"]) for v in d["licenses"].values())
    duration = (latest - start).days + 1
    uncovered = max(0, (until - latest).days)
    return review(
        "three-way-term",
        f"当前三方共同授权申报覆盖 {duration} 天，计划尾部缺口 {uncovered} 天",
        "start last planned_end gap_days",
        [(str(start), str(latest), str(until), uncovered)],
        bind=key,
        coverage_days=duration,
        gap_days=uncovered,
    )


def features():
    sources = {t.step: t for t in ops_panel.features()}
    # Host and review examples share the same real contract as tools 373 and 379.
    setup = deepcopy(sources[373].fields)
    votes = deepcopy(sources[379].fields)
    packet = {k: v[1] for k, v in votes.items()}
    pack = packet["pack"]
    batch = pack["batch"]
    again = deepcopy(packet)
    again["ballots"][0]["aligned"]["A"]["fidelity"] = 55
    use = deepcopy(setup)
    for i, v in enumerate(use["licenses"][1].values()):
        v["uses"].append("publish")
        if i == 0:
            v["until"] = "2026-04-04"
    return [
        Task(
            521,
            "三图标色偏差掩膜",
            "主持人检查同题同位色块，每通道绝对误差超界的像素输出白色。",
            {
                **setup,
                "rgb": ("目标 RGB", [90, 70, 80]),
                "box": ("左、上、宽、高", [2, 2, 10, 10]),
                "tolerance": ("通道容差", 25),
            },
            color_patch,
            "三张 10 × 10 像素差异掩膜，按图签关联。",
            "越界或缺图拒绝。",
        ),
        Task(
            522,
            "候选高光暗部截断",
            "核对三家匿名小样灰度直方图两端落点，阈值含端点。",
            {**setup, "low": ("暗部阈值", 30), "high": ("高光阈值", 220)},
            exposure,
            "各图两端像素占比均在零和一之间。",
            "暗部不小于高光，或缺许可拒绝。",
        ),
        Task(
            523,
            "同题改幅部件保留",
            "等比例中心裁切三张图，按同名保护框复核部件损失。",
            {
                **setup,
                "aspect": ("目标宽高比", [1, 2]),
                "zones": (
                    "匿名图签、部件编号及矩形",
                    [{"slot": s, "id": "hub", "box": [2, 2, 8, 8]} for s in SLOTS],
                ),
            },
            frame_loss,
            "每张各损失 16 个保护像素。",
            "标记不齐或超预算拒绝。",
        ),
        Task(
            524,
            "实际图序曝光核验",
            "从实际席位图序和投票计算不同位置的曝光数与评分均值。",
            {
                **votes,
                "orders": (
                    "每席实际图序",
                    [
                        {"batch": batch, "seat": 1, "order": ["A", "B", "C"]},
                        {"batch": batch, "seat": 2, "order": ["B", "C", "A"]},
                    ],
                ),
            },
            order_balance,
            "每位置各两条观察，未完全平衡。",
            "漏席、重席、错批拒绝。",
        ),
        Task(
            525,
            "单席分项离群定位",
            "标注偏离各项中位数达到指定绝对阈值的席位，不自动改票。",
            {**votes, "difference": ("偏差阈值", 10)},
            outliers,
            "相同评分无偏离。",
            "阈值为零或席位未齐拒绝。",
        ),
        Task(
            526,
            "评审门槛一致性",
            "按每对席位的三个匿名图签计算资格判断的一致率计数与 Cohen κ。",
            votes,
            consensus,
            "两席均恒判达标，κ 留空。",
            "混批或重复席位拒绝。",
        ),
        Task(
            527,
            "双门槛单席分歧",
            "同一席位同时触发两个技术门槛只计一次，标记单席分歧。",
            votes,
            veto,
            "样例无淘汰席位。",
            "缺图评分或分值超过一百分拒绝。",
        ),
        Task(
            528,
            "同图复评分数漂移",
            "在题面、图片指纹及席位不变时逐项比较复评分数和技术门槛。",
            {**votes, "again": ("同批复评记录", again)},
            revisions,
            "复评后 A 有一席跌破门槛。",
            "复评席位变化拒绝。",
        ),
        Task(
            529,
            "阻断缺陷与高分冲突",
            "找出工程审查已阻断但分数仍达标的匿名图签。",
            {
                **votes,
                "flags": (
                    "部位与问题等级",
                    [
                        {
                            "seat": 1,
                            "batch": batch,
                            "slot": "C",
                            "area": "joint",
                            "level": "block",
                        }
                    ],
                ),
            },
            marked,
            "C 的连接处存在 1 条冲突。",
            "未知缺陷、重报或混批拒绝。",
        ),
        Task(
            530,
            "三方共同使用期限",
            "主持人复核三家同题原件、限额与发布范围，按最早到期日计算共同使用缺口。",
            {**use, "until": ("计划使用末日，含当日", "2026-04-09")},
            service_window,
            "共同申报覆盖 4 天，末尾缺 5 天。",
            "撤回、用途不符或许可缺失拒绝。",
        ),
    ]
