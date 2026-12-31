"""Collect an anonymous five-point shot report; no paths, images or text leave the workstation."""

import itertools
import json

from PIL import Image, ImageFilter, ImageStat

from .process_shot import BASE, KEYS, LIMITS, SHOTS, decision
from .scene_direction import _fields, _number


def stats(path):
    with Image.open(path, formats=["PNG"]) as im:
        if im.width * 9 != im.height * 16 or im.width > 3840 or im.mode != "RGB":
            raise ValueError("需要 16:9 的 RGB 渲染图")
        return image_stats(im)


def image_stats(im):
    y = im.resize((320, 180)).convert("L")
    h = y.histogram()
    n = sum(h)
    details = y.filter(ImageFilter.FIND_EDGES).crop((2, 2, 318, 178))
    return {
        "mean": round(ImageStat.Stat(y).mean[0], 2),
        "sd": round(ImageStat.Stat(y).stddev[0], 2),
        "black_pct": round(100 * sum(h[:11]) / n, 3),
        "white_pct": round(100 * sum(h[245:]) / n, 3),
        "edge": round(ImageStat.Stat(details).mean[0], 2),
    }


def measured(folder):
    return [stats(folder / f"{i:04d}.png") for i in KEYS]


def validate(seq):
    if type(seq) is not list or len(seq) != len(KEYS):
        raise ValueError("需要全套预览帧")
    for row in seq:
        _fields(row, "mean sd black_pct white_pct edge")
        for key, x in row.items():
            _number(x, 0, 100 if key.endswith("_pct") else 255)


def metrics(seq):
    """A technical heuristic for this SDR demonstration, not an aesthetic score."""
    validate(seq)
    means = [x["mean"] for x in seq]
    dark = max(x["black_pct"] for x in seq)
    bright = max(x["white_pct"] for x in seq)
    detail = sum(x["edge"] for x in seq) / len(seq)
    delta = max(abs(x - y) for x, y in itertools.pairwise(means))
    average = sum(means) / len(means)
    issues = []
    if average < 98:
        issues.append("low_mids")
    if average > 138:
        issues.append("high_mids")
    if dark > 6:
        issues.append("blocked_shadows")
    if bright > 2:
        issues.append("highlight_loss")
    if delta > 22:
        issues.append("brightness_step")
    if min(x["sd"] for x in seq) < 12:
        issues.append("low_contrast")
    loss = (
        max(0, 98 - average, average - 138)
        + 2 * max(0, dark - 6)
        + 4 * max(0, bright - 2)
        + max(0, delta - 22)
    )
    return {
        "mean": round(average, 3),
        "dark": dark,
        "bright": bright,
        "delta": round(delta, 3),
        "detail": round(detail, 3),
        "issues": issues,
        "loss": round(loss, 3),
    }


def prompt(shot, seq):
    if type(shot) is not str or shot not in SHOTS:
        raise ValueError("未知镜头")
    m = metrics(seq)
    report = json.dumps(
        {
            "shot": shot,
            "frames": list(KEYS),
            "data": seq,
            "metrics": m,
            "current": BASE,
            "bounds": LIMITS,
        },
        separators=(",", ":"),
        allow_nan=False,
    )
    return (
        """你是工业机械三维镜头的曝光和动态技术审片师。只能根据本地统计推断，不可声称看到了图像。以下是按时序排列的五帧 SDR 灰度平均值 mean、标准差 sd、黑位≤10和白位≥245占画面百分比及边缘强度 edge。
目标是保留明暗细节。平均亮度在 98 到 138，优选 106 附近，单帧白位尽量小于2%、黑位小于6%，相邻抽样亮度差≤22。参数 ev 是初始曝光的增量，fill 是补光倍数，rim 是轮廓光倍数，shutter 是快门占帧周期比例。注意只允许调节这四个参数。低中间调优先温和增加曝光，保护高光，保留质感。完全达标可保留。不能建议修改设备、转速、几何或相机。只回复合法 JSON 对象，严格按 {"decision":"revise","diagnosis":"简短中文说明","controls":{"ev":0.25,"fill":1.1,"rim":0.95,"shutter":0.36}}，若 decision 为 keep 则 controls 必须严格等于 current。所有范围见 bounds。
"""
        + report
    )


def propose(shot, seq, *, profile=None, config=None, replay=None):
    text = prompt(shot, seq)
    if sum(x is not None for x in (profile, config, replay)) > 1:
        raise ValueError("只能选择一条复核路径")
    if profile is not None or config is not None:
        from .scene_provider import generate

        receipt, raw = generate(text, profile=profile, config=config, max_tokens=1000)
        result = decision(raw)
    elif replay is not None:
        if not replay.is_file() or replay.is_symlink() or replay.stat().st_size > 4096:
            raise ValueError("请检查离线复核稿")
        result = decision(replay.read_text(encoding="utf-8"))
        receipt = {"mode": "replay"}
    else:
        m = metrics(seq)
        values = dict(BASE)
        if m["mean"] < 98 or m["mean"] > 138:
            values["ev"] = round(max(-0.45, min(0.55, (108 - m["mean"]) * 0.017)), 3)
        if m["bright"] > 2:
            values["rim"] = 0.78
        if m["dark"] > 6:
            values["fill"] = 1.28
        receipt = {"mode": "local"}
        result = {
            "decision": "keep" if values == BASE else "revise",
            "diagnosis": "按本机曝光规则复查",
            "controls": values,
        }
    return {"proposal": result, "receipt": receipt}


def choose(before, after):
    a, b = metrics(before), metrics(after)
    checks = {
        "lower_loss": b["loss"] + 0.01 < a["loss"],
        "edges": b["detail"] >= 0.87 * a["detail"],
        "no_new_issues": set(b["issues"]) <= set(a["issues"]),
        "white": b["bright"] <= max(2, a["bright"] + 0.2),
        "black": b["dark"] <= max(6, a["dark"] + 0.2),
        "contrast": all(x["sd"] >= 12 for x in after),
    }
    return {
        "before": a,
        "after": b,
        "checks": checks,
        "selected": "revision" if all(checks.values()) else "initial",
    }
