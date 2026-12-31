"""Validated, bounded controls shared by the offline and model-assisted passes."""

import json

from .scene_direction import _fields, _number, _unique

SHOTS = {"mill": "mill", "charge": "mill", "turbine": "turbine", "steam": "turbine"}
KEYS = (1, 25, 49, 73, 96)
LIMITS = {
    "ev": (-0.65, 0.75),
    "fill": (0.65, 1.55),
    "rim": (0.65, 1.35),
    "shutter": (0.2, 0.55),
}
BASE = {"ev": 0.0, "fill": 1.0, "rim": 1.0, "shutter": 0.36}


def controls(params):
    _fields(params, "ev fill rim shutter")
    for name, bounds in LIMITS.items():
        _number(params[name], *bounds)
    return params


def decision(raw):
    if not isinstance(raw, str) or len(raw.encode()) > 4096:
        raise ValueError("缺少有效导演建议")
    d = json.loads(raw, object_pairs_hook=_unique)
    _fields(d, "decision diagnosis controls")
    if (
        d["decision"] not in ("keep", "revise")
        or not isinstance(d["diagnosis"], str)
        or not 0 < len(d["diagnosis"].strip()) <= 180
    ):
        raise ValueError("审片决策或诊断格式错误")
    controls(d["controls"])
    if (d["controls"] == BASE) != (d["decision"] == "keep"):
        raise ValueError("决策与参数变化不符")
    return d


def mitigate(selection, params):
    controls(params)
    a, b = selection["before"], selection["after"]
    if (
        selection["selected"] != "initial"
        or b["loss"] >= a["loss"]
        or not selection["attempted"]
    ):
        return None
    issues = set(b["issues"]) - set(a["issues"])
    if issues == {"highlight_loss"} and params["ev"] > 0:
        return controls(
            dict(
                params,
                ev=round(params["ev"] * 0.36, 4),
                rim=max(0.65, min(0.88, params["rim"])),
            )
        )
    if issues == {"blocked_shadows"} and params["ev"] < 0:
        return controls(
            dict(
                params, ev=round(params["ev"] * 0.36, 4), fill=max(1.12, params["fill"])
            )
        )
    return None


def check_finish(data):
    from .scene_direction import _color

    if (
        type(data) is not dict
        or not data
        or not set(data) <= {"drum", "motor", "yellow", "ring"}
    ):
        raise ValueError("面漆分组不符")
    for row in data.values():
        _fields(row, "srgb tint_linear variation wear views")
        _color(row["srgb"])
        if type(row["tint_linear"]) is not list or len(row["tint_linear"]) != 3:
            raise ValueError("面漆色度不完整")
        for x in row["tint_linear"]:
            _number(x, 0.18, 2.5)
        _number(row["variation"], 0, 0.35)
        _number(row["wear"], 0, 1)
        if type(row["views"]) is not int or row["views"] < 1:
            raise ValueError("缺少参考区域")
    return data


def photo_settings(doc):
    if (
        doc.get("schema") != "frametrace.photo-finish.v1"
        or doc.get("scope") != "photographic_appearance_only"
    ):
        raise ValueError("无效的照片外观参考")
    return check_finish({k: v for k, v in doc["materials"].items() if k != "ore"})
