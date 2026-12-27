"""Bounded, deterministic primitives for de-identified teaching records."""

import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime
from fractions import Fraction
from functools import wraps


def need(test, message):
    if not test:
        raise ValueError(message)


def text(value, limit=160):
    need(
        type(value) is str
        and 0 < len(value.strip()) <= limit
        and not any(unicodedata.category(s) in {"Cc", "Cs", "Zl", "Zp"} for s in value),
        "需要非空单行文本",
    )
    return value.strip()


def token(value):
    need(
        re.fullmatch(r"[\w.-]{1,64}", text(value, 64))
        and value == value.strip()
        and value not in {".", "..", "prototype", "constructor"}
        and not value.startswith("__"),
        "仅使用无空白的匿名代号",
    )
    return value


def items(value, limit=400, empty=False):
    need(
        type(value) is list and (empty or value) and len(value) <= limit,
        "列表为空或条目数超限",
    )
    return value


def integer(value, low=0, high=10**12):
    need(type(value) is int and low <= value <= high, "整数超出允许范围")
    return value


def boolean(value):
    need(type(value) is bool, "请使用是或否")
    return value


def enum(value, allowed):
    need(isinstance(value, str) and value in allowed, "可选项无效")
    return value


def amount(value):
    need(
        type(value) in (float, int, str)
        and re.fullmatch(r"(0|[1-9][0-9]{0,11})(\.[0-9]{1,6})?", str(value)),
        "量价须为非负十进制，至多六位小数",
    )
    return Fraction(str(value))


def decimal(value):
    from decimal import Decimal, localcontext

    value = Fraction(value)
    with localcontext() as ctx:
        ctx.prec = 54
        result = format(Decimal(value.numerator) / Decimal(value.denominator), "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def sha(value):
    need(
        type(value) is str and re.fullmatch("[0-9a-f]{64}", value),
        "请使用小写 SHA-256 摘要",
    )
    return value


def digest(obj):
    return hashlib.sha256(
        json.dumps(
            obj,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def instant(s):
    try:
        t = datetime.fromisoformat(text(s, 48))
    except ValueError as exc:
        raise ValueError("请使用含时区的日期时间") from exc
    need(t.tzinfo is not None and "T" in s, "时间须含 T 与时区")
    return t.astimezone(UTC)


def codes(seq, empty=False):
    out = [token(x) for x in items(seq, empty=empty)]
    need(len(set(out)) == len(out), "代号不得重复")
    return out


def rows(seq, field="id"):
    result = {}
    for x in items(seq):
        k = token(x[field])
        need(k not in result, "同一代号有多个记录")
        result[k] = x
    return result


def ratio(s):
    need(
        type(s) in (int, str)
        and re.fullmatch(r"[1-9][0-9]{0,8}(/[1-9][0-9]{0,8})?", str(s)),
        "时基与帧率用正整数或分数",
    )
    return Fraction(s)


def normalize(s):
    return "".join(
        c
        for c in unicodedata.normalize("NFKC", s).casefold()
        if not c.isspace() and unicodedata.category(c) != "Cf"
    )


def action(title, hint, fn, example, tags, upstream):
    @wraps(fn)
    def run(d):
        need(type(d) is dict, "请输入一个对象")
        need(set(example) <= d.keys(), "缺少必填参数")
        try:
            result = fn(d)
            need(type(result) is dict, "计算结果不可用")
            return {"ok": True, **result}
        except (
            KeyError,
            IndexError,
            TypeError,
            AttributeError,
            ArithmeticError,
            RecursionError,
        ) as exc:
            raise ValueError("输入结构、编号引用或数值范围不合法") from exc

    return {
        "title": title,
        "hint": hint,
        "run": run,
        "example": example,
        "tags": tags.split(),
        "requires": list(example),
        "upstream": upstream.split(),
    }
