"""Strict, bounded local inputs. No dispatch, account changes or approval writes."""

import csv
import io
import json
import math
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256

from .core import Result


def need(ok, message):
    if not ok:
        raise ValueError(message)


def text(value, limit=100):
    need(
        type(value) is str
        and 0 < len(value) <= limit
        and value.strip() == value
        and not any(ord(c) < 32 and c not in "\n\t" for c in value),
        f"需要 1–{limit} 字非空文本，去掉首尾空白",
    )
    return value


def code(value):
    need(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,63}", text(value)),
        "编号限 64 位字母、数字及 . _ : -，以字母或数字开头",
    )
    return value


def fields(obj, required):
    keys = required.split() if isinstance(required, str) else list(required)
    need(type(obj) is dict and set(obj) == set(keys), "字段应为 " + ", ".join(keys))
    return obj


def seq(value, minimum=1, maximum=500):
    need(
        type(value) is list and minimum <= len(value) <= maximum,
        f"列表长度应为 {minimum}–{maximum}",
    )
    return value


def rows(value, keys, unique=None, *, minimum=1, maximum=500):
    seen = set()
    for row in seq(value, minimum, maximum):
        fields(row, keys)
        if unique:
            token = code(row[unique])
            need(token not in seen, f"存在重复 {unique} 编号")
            seen.add(token)
    return value


def codes(value, minimum=1, maximum=500):
    original = seq(value, minimum, maximum)
    need(len(set(map(code, original))) == len(original), "列表含重复编号")
    return original


def day(value):
    need(re.fullmatch(r"\d{4}-\d{2}-\d{2}", text(value)), "日期格式为 YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("不是有效的日历日期") from exc


def number(value, low=-(10**12), high=10**12):
    need(
        type(value) in (int, float) and low <= value <= high and math.isfinite(value),
        f"数值应在 {low} 到 {high} 之间",
    )
    need(value == 0 or abs(value) >= 1e-8, "数值过小，请更换计量单位")
    return Decimal(str(value))


def integer(value, low=0, high=10**12):
    need(type(value) is int and low <= value <= high, f"需要 {low} 至 {high} 的整数")
    return value


def flag(value):
    need(type(value) is bool, "开关必须是 true 或 false")
    return value


def rounded(value, places=4):
    return float(
        Decimal(value).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    )


def digest(raw):
    return sha256(raw).hexdigest()


def checksum(value):
    need(re.fullmatch(r"[0-9a-f]{64}", text(value)), "需要 64 位小写 SHA-256")
    return value


def encoded(value):
    return json.dumps(
        value,
        allow_nan=False,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def sheet(header, entries):
    output = io.StringIO(newline="")
    out = csv.writer(output, quoting=csv.QUOTE_ALL)
    out.writerow(header)
    for line in entries:
        out.writerow(
            [
                "'" + v
                if type(v) is str
                and v.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
                else v
                for v in line
            ]
        )
    return output.getvalue().encode("utf-8-sig")


def result(title, data, report, warnings=(), files=None):
    packet = {
        "scope": "local-analysis",
        "independent_acceptance": False,
        "dispatched": False,
        "published": False,
        "summary": title,
        "data": data,
        "warnings": list(warnings),
    }
    return Result(
        title,
        data,
        list(warnings),
        {report + ".json": encoded(packet), **(files or {})},
    )
