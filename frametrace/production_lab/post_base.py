"""Bounded, offline-only helpers shared by the post-production suite."""

import csv
import io
import json
import math
import re

from .core import Feature, Result


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def real(value, lo=-1e7, hi=1e7, label="数值"):
    require(
        type(value) in (int, float) and lo <= value <= hi and math.isfinite(value),
        f"{label}需在 {lo} 到 {hi} 之间",
    )
    return value


def whole(value, lo=0, hi=10_000_000, label="帧数"):
    require(
        type(value) is int and lo <= value <= hi, f"{label}须为 {lo} 到 {hi} 间的整数"
    )
    return value


def word(value, limit=128):
    require(
        isinstance(value, str)
        and bool(value.strip())
        and len(value) <= limit
        and value.isprintable(),
        "文字为空、过长或含控制字符",
    )
    return value.strip()


def code(value, limit=40):
    require(
        isinstance(value, str)
        and len(value) <= limit
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value),
        "编号仅允许英文、数字及中间的点、下划线或横杠",
    )
    return value


def seq(items, lo=1, hi=500):
    require(
        isinstance(items, list) and lo <= len(items) <= hi, f"列表应有 {lo} 到 {hi} 项"
    )
    return items


def schema(items, keys, lo=1, hi=500):
    expected = set(keys.split())
    for row in seq(items, lo, hi):
        require(isinstance(row, dict) and set(row) == expected, "每行字段须为 " + keys)
    return items


def binary_json(obj):
    return json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False).encode()


def csv_bytes(header, records):
    def clean(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    out = io.StringIO(newline="")
    w = csv.writer(out)
    w.writerow(header)
    for row in records:
        w.writerow([clean(v) for v in row])
    return out.getvalue().encode("utf-8-sig")


def packet(summary, name, data, warnings=None):
    return Result(summary, data, warnings or [], {name + ".json": binary_json(data)})


def card(step, title, goal, fields, handler, acceptance, negative):
    return Feature(step, title, goal, fields, handler, acceptance, negative)
