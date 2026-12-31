"""Local projections for restoring panels, guided entry and reviewing frames."""

import base64
import json
import re
from hashlib import sha256

from ..decision_next import check, indexed, key, num, result, whole
from ..review_lab import parse


def restore(d):
    check(d["dirty"] is False, "先保存或撤回待处理修改")
    screens = indexed(d["screens"])
    fallback = screens[key(d["primary"])]
    panels = []
    for name, p in indexed(d["panels"]).items():
        target = screens.get(key(p["screen"])) if d["permission"] is True else None
        screen = target or fallback
        w, h = whole(screen["width"]), whole(screen["height"])
        check(
            min(w, h) >= 100
            and all(type(x) is int for x in (p["x"], p["y"], screen["x"], screen["y"]))
        )
        width = min(w, max(320, whole(p["width"])))
        height = min(h, max(260, whole(p["height"])))
        x = max(screen["x"], min(screen["x"] + w - width, p["x"]))
        y = max(screen["y"], min(screen["y"] + h - height, p["y"]))
        panels.append(
            {
                "panel": name,
                "group": key(p["group"]),
                "screen": screen["id"],
                "x": x,
                "y": y,
                "width": width,
                "height": height,
                "relocated": not target,
                "focus": key(p["focus"]),
                "draft": key(p["draft"]),
            }
        )
    return result([], panels=panels)


cases = {"mechanical": 19, "power": 31, "bank": 41, "film": 51}


def blank(node):
    if isinstance(node, dict):
        return {k: blank(v) for k, v in node.items()}
    if isinstance(node, list):
        return [blank(node[0])] if node else []
    if isinstance(node, str):
        return ""
    if type(node) is bool:
        return False
    return 0 if node is not None else None


def trial(d):
    from ..review_lab import group

    n = cases[d["domain"]]
    check(
        set(d) == {"domain", "mode"} and d["mode"] in ("read", "copy"),
        "自有资料与示例必须分开",
    )
    module = group(n)
    x = module.examples()[n]
    if d["mode"] == "copy":
        content = json.dumps(blank(x), ensure_ascii=False, indent=2).encode()
        return result(
            [],
            target=n,
            artifacts=[
                {
                    "name": f"task-{n}-empty.json",
                    "mime": "application/json",
                    "base64": base64.b64encode(content).decode(),
                }
            ],
            steps=["保存空白表单", "切换到目标工序", "导入后填写所需字段"],
        )
    r = module.run(n, x)
    return result(
        [],
        steps=["检查输入", "核对结果", "使用空白副本"],
        target=n,
        sample_state=r["state"],
        sample_fields=list(x),
        artifacts=[
            a
            for a in r.get("artifacts", [])
            if a["mime"] in ("image/png", "image/svg+xml")
        ],
        svg=r.get("svg"),
    )


def parity(d):
    digests = {}
    for k in ("form", "cli", "api"):
        raw = d[k].encode("utf-8")
        data, _ = parse(raw)
        check(data, "输入不可为空")
        digests[k] = sha256(
            json.dumps(
                data, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode()
        ).hexdigest()
    return result(
        [] if len(set(digests.values())) == 1 else ["关键字段、类型或值不同"],
        digests=digests,
    )


def frames(d):
    steps = indexed(d["steps"])
    millis = whole(d["fps_den"]) * 1000
    rate = whole(d["fps_num"])
    check(rate and millis)
    binding = d.get("media_binding")
    if "media_binding" in d:
        check(
            type(binding) is dict
            and set(binding) == {"sha256", "frames"}
            and re.fullmatch("[a-f0-9]{64}", key(binding["sha256"]))
            and 1 <= whole(binding["frames"]) <= 864000
            and all(
                whole(s["start"]) < whole(s["end"]) <= binding["frames"]
                for s in steps.values()
            ),
            "请核对标注的母带摘要、总帧数和片段范围",
        )
    markers = []
    for label, row in indexed(d["annotations"]).items():
        start = whole(row["frame"])
        step = steps[key(row["step"])]
        check(whole(step["start"]) <= start < whole(step["end"]), "标注帧超出对应片段")
        markers.append(
            {
                "id": label,
                "session": key(d["session"]),
                "frame": start,
                "ms": start * millis // rate,
                "step": step["id"],
                "source": key(step["source"]),
                "description": key(row["note"]),
            }
        )
    return result(
        [],
        markers=sorted(markers, key=lambda m: m["frame"]),
        **({"media_binding": binding} if binding else {}),
    )


def luminance(color):
    check(re.fullmatch("#[0-9A-Fa-f]{6}", color), "使用六位色值")
    channels = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(
        w * (x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4)
        for x, w in zip(channels, (0.2126, 0.7152, 0.0722))
    )


def accessibility(d):
    findings = []
    rows = []
    for name, item in indexed(d["controls"]).items():
        low, high = sorted([luminance(item[k]) for k in ("fg", "bg")])
        ratio = (high + 0.05) / (low + 0.05)
        if ratio < 4.5:
            findings.append(name + " 文字对比度不足")
        if min(num(item["width"]), num(item["height"])) < 44:
            findings.append(name + " 触摸区域不足")
        if item["keyboard"] is not True or not item["label"].strip():
            findings.append(name + " 需键盘入口和朗读名称")
        rows.append({"id": name, "contrast": round(ratio, 3)})
    return result(findings, controls=rows)


def run(n, d):
    try:
        return {91: restore, 92: trial, 94: parity, 95: frames, 96: accessibility}[n](d)
    except (KeyError, AttributeError, TypeError, OverflowError) as err:
        raise ValueError("请核对输入项和类型") from err


def examples():
    return {
        91: {
            "dirty": False,
            "permission": False,
            "primary": "main",
            "screens": [{"id": "main", "x": 0, "y": 0, "width": 1280, "height": 800}],
            "panels": [
                {
                    "id": "review",
                    "group": "制作",
                    "screen": "removed",
                    "x": -1440,
                    "y": 40,
                    "width": 460,
                    "height": 600,
                    "focus": "track",
                    "draft": "A1",
                }
            ],
        },
        92: {"domain": "mechanical", "mode": "read"},
        94: {k: '{"frame":19,"speaker":"A"}' for k in ("form", "api", "cli")},
        95: {
            "session": "示例",
            "fps_num": 24000,
            "fps_den": 1001,
            "steps": [{"id": "S1", "start": 0, "end": 72, "source": "图纸 2 · A3"}],
            "annotations": [
                {"id": f"注{i}", "frame": i * 24, "step": "S1", "note": note}
                for i, note in enumerate(["入画", "轴心", "转向"])
            ],
        },
        96: {
            "controls": [
                {
                    "id": "review",
                    "label": "开始核对",
                    "keyboard": True,
                    "width": 104,
                    "height": 44,
                    "fg": "#102522",
                    "bg": "#8edec9",
                }
            ]
        },
    }
