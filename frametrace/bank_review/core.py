"""Shared bounds. All inputs are anonymous teaching records, not credentials."""

import base64
import binascii
import hashlib
import json
import math
import unicodedata

from ..advisor.cases_core import need


def bounded(value):
    pending = [(value, 0)]
    size = count = 0
    while pending:
        v, depth = pending.pop()
        count += 1
        need(depth <= 16 and count <= 24000, "超出本次检查的层数或条数")
        if type(v) is dict:
            need(len(v) <= 500 and all(type(k) is str for k in v), "请检查对象字段")
            pending.extend((k, depth + 1) for k in v)
            pending.extend((a, depth + 1) for a in v.values())
        elif type(v) is list:
            need(len(v) <= 2000, "请分批复核")
            pending.extend((a, depth + 1) for a in v)
        elif type(v) is str:
            size += len(v.encode())
            need(size <= 12 * 1024**2, "材料过大，请分批复核")
        elif type(v) is float:
            need(math.isfinite(v), "需要有限数值")
        elif type(v) is int:
            need(abs(v) < 2**53, "数值过大")
        else:
            need(v is None or type(v) is bool, "请使用 JSON 输入")


def fields(row, required, optional=""):
    keys = set(required.split())
    need(
        type(row) is dict and keys <= row.keys() <= keys.union(optional.split()),
        "字段缺失或含未知字段",
    )


def flat(s):
    return "".join(
        c for c in unicodedata.normalize("NFKC", s).casefold() if c.isalnum()
    )


def code(raw):
    return hashlib.sha256(raw).hexdigest()


def decode(raw, limit=1024 * 1024):
    need(type(raw) is str and 0 < len(raw) <= 4 * ((limit + 2) // 3), "请检查材料长度")
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("请使用有效的 Base64 文件") from exc
    need(0 < len(data) <= limit, "请检查材料长度")
    return data


def artifact(name, mime, data):
    return {"name": name, "mime": mime, "base64": base64.b64encode(data).decode()}


def no_duplicate(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "重复字段")
    return d


def parse(raw):
    data = json.loads(raw, object_pairs_hook=no_duplicate)
    bounded(data)
    return data
