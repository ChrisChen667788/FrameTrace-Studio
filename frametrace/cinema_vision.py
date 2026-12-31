"""On-device pixel review. No model discovery, model pulling, redirects, or cloud fallback."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
from collections import Counter
from pathlib import Path

import httpx
from PIL import Image

from .scene_direction import _fields, _number, _unique

BASE = {
    "ev": 0.0,
    "fill": 1.0,
    "rim": 1.0,
    "distance": 1.0,
    "focus": 1.0,
    "roughness": 0.0,
}
LIMITS = {
    "ev": (-0.5, 0.5),
    "fill": (0.75, 1.45),
    "rim": (0.7, 1.3),
    "distance": (0.92, 1.12),
    "focus": (0.95, 1.05),
    "roughness": (-0.07, 0.07),
}
SUBJECTS = {
    "drum": "湿磨机整机，设备与驱动装配",
    "rotor": "汽轮机转子叶片特写，画幅可有意裁切轴端",
    "wet": "湿磨滚筒横截面，磨球与矿石颗粒在矿浆中相互接触",
}
SCHEMA = "frametrace.cinema-vision.v1"
ISSUES = {
    "geometry": ["penetration", "floating"],
    "material": ["plastic", "mirror"],
    "composition": ["cropped", "too_small", "defocus"],
    "lighting": ["crushed", "blown", "flat"],
}
# Screen-space, viewer's top left to bottom right. Never infer depth from one image.
REGIONS = ["TL", "TC", "TR", "ML", "MC", "MR", "BL", "BC", "BR", "all", "unknown"]
CHANGES = {
    "plastic": {"roughness": -0.035},
    "mirror": {"roughness": 0.045},
    "cropped": {"distance": 1.085},
    "too_small": {"distance": 0.955},
    "crushed": {"ev": 0.2, "fill": 1.25},
    "blown": {"ev": -0.2, "rim": 0.85},
    "flat": {"rim": 1.15, "fill": 0.88},
}


def controls(params):
    _fields(params, " ".join(LIMITS))
    for key, bounds in LIMITS.items():
        _number(params[key], *bounds)
    return params


def prompt(shot):
    if type(shot) is not str or shot not in SUBJECTS:
        raise ValueError("未知工业镜头")
    return (
        "Point to the most obvious CGI rendering defect in this industrial scene. "
        "Choose ONE label from the following: penetration, floating, plastic, mirror, cropped, "
        "too_small, defocus, crushed, blown, flat. Ignore intentional close-ups and background blur. "
        "Respond as JSON array with label and bbox_2d using coordinates 0 to 1000. "
        "If none is visible, respond []."
    )


def _object(fields):
    return {
        "type": "object",
        "properties": fields,
        "required": list(fields),
        "additionalProperties": False,
    }


def response_schema():
    return {
        "type": "array",
        "maxItems": 4,
        "items": _object(
            {
                "label": {
                    "type": "string",
                    "enum": [name for labels in ISSUES.values() for name in labels],
                },
                "bbox_2d": {
                    "type": "array",
                    "minItems": 4,
                    "maxItems": 4,
                    "items": {"type": "integer", "minimum": 0, "maximum": 1000},
                },
            }
        ),
    }


def _boxes(text):
    # Some local runtimes return a complete Markdown fence even with format set.
    wrapped = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n\s*```", text.strip(), re.DOTALL)
    try:
        rows = json.loads(wrapped[1] if wrapped else text, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError("需返回定位框 JSON 数组") from None
    return _locate(rows)


def _locate(rows):
    if type(rows) is not list or len(rows) > 4:
        raise ValueError("定位框格式不符")
    resolved = {name: {"issue": "none", "zone": "unknown"} for name in ISSUES}
    seen = set()
    for item in rows:
        _fields(item, "label bbox_2d")
        label = item["label"]
        coords = item["bbox_2d"]
        if (
            type(coords) is not list
            or len(coords) != 4
            or any(type(v) is not int or not 0 <= v <= 1000 for v in coords)
        ):
            raise ValueError("定位坐标越界")
        x1, y1, x2, y2 = coords
        if x2 <= x1 or y2 <= y1:
            raise ValueError("定位框面积无效")
        key = next((name for name, options in ISSUES.items() if label in options), None)
        if key is None or resolved[key]["issue"] not in ("none", label):
            raise ValueError("未知或冲突的问题类型")
        identity = (label, *coords)
        if identity in seen:
            raise ValueError("重复定位")
        seen.add(identity)
        if resolved[key]["issue"] == label:
            # Keep every distinct box, but one vote per frame and class.
            continue
        zone = REGIONS[3 * ((y1 + y2) * 3 // 2000) + (x1 + x2) * 3 // 2000]
        resolved[key] = {"issue": label, "zone": zone}
    return rows, findings(resolved)


def findings(rows):
    _fields(rows, " ".join(ISSUES))
    result = {}
    for name, choices in ISSUES.items():
        row = rows[name]
        _fields(row, "issue zone")
        issue = row["issue"]
        if issue not in ["none", "uncertain", *choices] or row["zone"] not in REGIONS:
            raise ValueError("审片分类或位置无效")
        result[name] = {
            "issue": issue,
            "zone": "unknown" if issue in ("none", "uncertain") else row["zone"],
        }
    return result


def propose(rows):
    """One conservative suggestion for the whole shot, never a geometry edit."""
    checked = [findings(row) for row in rows]
    if not checked:
        raise ValueError("缺少审片数据")
    edits = {}
    checks = []
    for name in ISSUES:
        votes = Counter(x[name]["issue"] for x in checked)
        issues = set(votes) - {"none", "uncertain"}
        if not issues:
            if votes["uncertain"] > len(rows) / 2:
                checks.append(name)
            continue
        # Suspected interpenetration and ambiguous focus direction require inspection.
        issue, count = votes.most_common(1)[0]
        if (
            len(issues) != 1
            or count <= len(rows) / 2
            or issue not in CHANGES
            or any(
                r[name]["zone"] == "unknown" and r[name]["issue"] in issues
                for r in checked
            )
        ):
            checks.append(name)
            continue
        edits.update(CHANGES[issue])
    status = "inspect" if checks else "revise" if edits else "keep"
    return {
        "decision": status,
        "controls": controls(BASE | (edits if not checks else {})),
        "inspect": checks,
    }


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _file(path, maximum):
    p = Path(path)
    if p.is_symlink() or not p.is_file() or p.stat().st_size > maximum:
        raise ValueError("文件不可用或过大")
    with p.open("rb") as f:
        data = f.read(maximum + 1)
    if not 0 < len(data) <= maximum:
        raise ValueError("文件大小不符")
    return data


def _frame(path):
    data = _file(path, 32 * 1024 * 1024)
    with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
        w, h = im.size
        if (
            im.mode != "RGB"
            or w * 9 != h * 16
            or not 160 <= w <= 3840
            or im.is_animated
        ):
            raise ValueError("请提供单帧 16:9 RGB 渲染 PNG")
        im.thumbnail((768, 432), Image.Resampling.LANCZOS)
        # Reconstruct from pixels only. In particular Blender writes file and scene metadata.
        cleaned = Image.frombytes("RGB", im.size, im.tobytes())
    buf = io.BytesIO()
    cleaned.save(buf, format="PNG")
    png = buf.getvalue()
    return {
        "sha256": _sha(data),
        "size": [w, h],
        "input_sha256": _sha(png),
        "input_size": list(cleaned.size),
    }, png


def _decode(data):
    try:
        parsed = json.loads(data, object_pairs_hook=_unique)
        if type(parsed) is dict:
            return parsed
    except (ValueError, TypeError, RecursionError):
        pass
    raise ValueError("审片回复格式错误")


def _post(client, method, payload):
    with client.stream(
        "POST",
        "/api/" + method,
        json=payload,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        if (
            response.status_code != 200
            or response.headers.get("content-encoding", "identity") != "identity"
        ):
            raise ValueError("本机视觉服务未正常响应")
        limit = 65536 if method == "chat" else 1048576
        data = bytearray()
        for chunk in response.iter_bytes(chunk_size=16384):
            data.extend(chunk)
            if len(data) > limit:
                raise ValueError("本机视觉回复过大")
        return _decode(data)


def _check_model(model):
    if (
        not isinstance(model, str)
        or not re.fullmatch(r"[A-Za-z0-9][a-zA-Z0-9._:-]{0,79}", model)
        or "cloud" in model.lower()
    ):
        raise ValueError("请指定本机模型名称")


def validate_route(ollama, replay):
    """Reject invalid local routes before starting an expensive render."""
    if ollama is not None and replay is not None:
        raise ValueError("本机模型与回放只能选择一条路径")
    if ollama is not None:
        _check_model(ollama)
    if replay is not None:
        _decode(_file(replay, 65536))


_USAGE_FIELDS = ("prompt_eval_count", "eval_count", "total_duration")


def _validate_receipt(receipt, count):
    # Validate the recorded shape and counters only. This is not an attestation.
    if type(receipt) is not dict or type(receipt.get("calls")) is not int:
        raise ValueError("审片回执格式错误")
    if receipt == {"mode": "replay", "calls": 0}:
        return
    _fields(receipt, "mode calls model usage")
    _check_model(receipt["model"])
    usage = receipt["usage"]
    if (
        receipt["mode"] != "ollama"
        or receipt["calls"] != count
        or type(usage) is not list
        or len(usage) != count
        or any(
            type(row) is not dict
            or not row.keys() <= set(_USAGE_FIELDS)
            or any(type(x) is not int or not 0 <= x <= 10**15 for x in row.values())
            for row in usage
        )
    ):
        raise ValueError("审片回执与画面数量或调用信息不符")


def _infer(client, model, text, png):
    data = _post(
        client,
        "chat",
        {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": text,
                    "images": [base64.b64encode(png).decode("ascii")],
                }
            ],
            "format": response_schema(),
            "stream": False,
            "think": False,
            "keep_alive": "30s",
            "options": {
                "temperature": 0,
                "seed": 138,
                "num_predict": 384,
                "num_ctx": 4096,
            },
        },
    )
    msg = data.get("message")
    if (
        data.get("model") != model
        or data.get("done") is not True
        or data.get("done_reason") != "stop"
        or data.get("error")
        or type(msg) is not dict
        or msg.get("role") != "assistant"
        or msg.get("tool_calls")
        or type(msg.get("content")) is not str
    ):
        raise ValueError("本机模型不符或未完整审片")
    counts = {
        k: data[k]
        for k in _USAGE_FIELDS
        if type(data.get(k)) is int and 0 <= data[k] <= 10**15
    }
    return *_boxes(msg["content"]), counts


def _pixel_checks(png, boxes):
    """Countercheck clipping allegations on the exact SDR pixels that reached the model."""
    checks = []
    for box in boxes:
        label = box["label"]
        if label not in ("blown", "crushed"):
            continue
        with Image.open(io.BytesIO(png), formats=["PNG"]) as im:
            # At least one model pixel, even for a very small reported box.
            x, y, right, bottom = [
                round(a * b / 1000)
                for a, b in zip(box["bbox_2d"], im.size * 2, strict=True)
            ]
            x, y = min(im.width - 1, x), min(im.height - 1, y)
            area = [x, y, max(x + 1, right), max(y + 1, bottom)]
            grey = im.crop(area).convert("L")
        hist = grey.histogram()
        clipped = sum(hist[245:]) if label == "blown" else sum(hist[:11])
        checks.append(
            {
                "label": label,
                "area": area,
                "luma": list(grey.getextrema()),
                "threshold": 245 if label == "blown" else 10,
                "pixels": sum(hist),
                "clipped": clipped,
                "min_fraction": 0.005,
                "supports_edit": clipped >= max(4, sum(hist) * 0.005),
            }
        )
    return checks


def _replay(file, manifest, inputs):
    doc = _decode(_file(file, 65536))
    _fields(doc, "schema shot prompt_sha256 frames proposal receipt")
    _validate_receipt(doc["receipt"], len(inputs))
    if any(doc.get(k) != v for k, v in manifest.items() if k != "frames"):
        raise ValueError("回放镜头或审片版本不符")
    rows = doc.get("frames")
    if type(rows) is not list or len(rows) != len(manifest["frames"]):
        raise ValueError("回放帧数不符")
    for row, (source, png) in zip(rows, inputs, strict=True):
        _fields(row, " ".join(source) + " boxes findings pixel_checks")
        if any(row[k] != v for k, v in source.items()):
            raise ValueError("回放图像或顺序不符")
        source["boxes"], source["findings"] = _locate(row["boxes"])
        if row["pixel_checks"] != _pixel_checks(png, source["boxes"]):
            raise ValueError("回放定位区域的像素记录不一致")
        if source["findings"] != row["findings"]:
            raise ValueError("回放缺陷和定位不一致")
    _fields(doc["proposal"], "decision controls inspect")
    controls(doc["proposal"]["controls"])
    return doc["proposal"]


def review(shot, paths, *, ollama=None, replay=None, port=11434):
    """Only explicit ollama= uses loopback. Otherwise make a manifest or replay bound findings."""
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("请指定有效本地端口")
    text = prompt(shot)
    if ollama is not None and replay is not None:
        raise ValueError("本机模型与回放只能选择一条路径")
    paths = list(paths)
    if not 1 <= len(paths) <= 8:
        raise ValueError("审片需要 1 到 8 张渲染图")
    inputs = [_frame(path) for path in paths]
    result = {
        "schema": SCHEMA,
        "shot": shot,
        "prompt_sha256": _sha(text.encode()),
        "frames": [item for item, _ in inputs],
    }
    if replay is not None:
        expected = _replay(replay, result, inputs)
        receipt = {"mode": "replay", "calls": 0}
    elif ollama is not None:
        _check_model(ollama)
        timings = []
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(150, connect=4),
            ) as client:
                info = _post(client, "show", {"model": ollama})
                capabilities = info.get("capabilities")
                if (
                    info.get("remote_host")
                    or info.get("remote_model")
                    or type(capabilities) is not list
                    or "vision" not in capabilities
                ):
                    raise ValueError("请使用已安装的本地视觉模型")
                for item, png in inputs:
                    item["boxes"], item["findings"], counts = _infer(
                        client, ollama, text, png
                    )
                    timings.append(counts)
        except httpx.HTTPError:
            raise ValueError("无法完成本机视觉审片") from None
        receipt = {
            "mode": "ollama",
            "model": ollama,
            "calls": len(timings),
            "usage": timings,
        }
    else:
        return result | {"receipt": {"mode": "manifest", "calls": 0}, "proposal": None}
    # Repeated identical model inputs are a single vote, even if metadata differs.
    votes = {}
    blocked = False
    for item, png in inputs:
        item["pixel_checks"] = _pixel_checks(png, item["boxes"])
        blocked |= any(not c["supports_edit"] for c in item["pixel_checks"])
        previous = votes.setdefault(item["input_sha256"], item["findings"])
        if previous != item["findings"]:
            raise ValueError("相同模型输入产生不同审片结论，请人工复核")
    proposal = propose(list(votes.values()))
    if blocked:
        proposal = {
            "decision": "inspect",
            "controls": dict(BASE),
            "inspect": sorted(set(proposal["inspect"]) | {"lighting"}),
        }
    if replay is not None and expected != proposal:
        raise ValueError("回放参数与缺陷记录不一致")
    return result | {"receipt": receipt, "proposal": proposal}
