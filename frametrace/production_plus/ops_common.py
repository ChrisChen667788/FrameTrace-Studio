"""Shared bounds and exports. All tables use fixed column names."""

from ..production_lab.delivery_common import code, need, result, sheet
from .base import Result


def unique(seen, key):
    need(key not in seen, "明细存在重复组合，请核对编号和范围")
    seen.add(key)


def ratio(n, d):
    return round(n / d, 8) if d else None


def identifier(value):
    value = code(value)
    need(value not in ("constructor", "prototype"), "请更换保留字编号")
    return value


def export(name, title, data, columns, records, *, warnings=(), files=None) -> Result:
    headers = columns.split()
    table = sheet(headers, ([row[c] for c in headers] for row in records))
    return result(title, data, name, warnings, {name + ".csv": table, **(files or {})})
