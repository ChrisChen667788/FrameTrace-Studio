"""Fixed schemas and safe exports for local review. Never authorize or dispatch."""

from ..production_lab.delivery_common import integer, need
from ..production_plus.ops_common import export


def table(name, title, columns, records, *, warnings=(), files=None, **summary):
    names = columns.split()
    lines = [dict(zip(names, r, strict=True)) for r in records]
    return export(
        name,
        title,
        {"items": lines, **summary},
        columns,
        lines,
        warnings=warnings,
        files=files,
    )


def positive(x):
    return integer(x, 1, 10**8)


def amount(x):
    return integer(x, 0, 10**8)


def ceildiv(n, d):
    need(n >= 0 and d > 0, "数量不能为负，计量单位必须大于零")
    return (n + d - 1) // d
