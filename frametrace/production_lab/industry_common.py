"""Shared validation for bounded engineering examples. No project or filesystem input."""

import csv
import io
import json
import math
import unicodedata


def check(ok, message):
    if not ok:
        raise ValueError(message)


def text(x, label="标识", limit=80):
    check(
        type(x) is str
        and x.strip() == x
        and 0 < len(x) <= limit
        and all(c.isprintable() and unicodedata.category(c) != "Cf" for c in x),
        f"{label}须为无首尾空格的单行文本，最多 {limit} 字",
    )
    return x


def number(v, label="参数", low=-1e9, high=1e9):
    check(
        type(v) in (int, float) and low <= v <= high and math.isfinite(v),
        f"{label}须为 {low:g} 到 {high:g} 的有限数值",
    )
    return v


def positive(v, label="数值", high=1e9):
    return number(v, label, 1e-8, high)


def integer(v, label="数量", low=1, high=10000):
    check(type(v) is int and low <= v <= high, f"{label}须为 {low} 到 {high} 的整数")
    return v


def array(data, label="数据", least=1, most=200):
    check(
        type(data) is list and least <= len(data) <= most,
        f"{label}须含 {least} 到 {most} 项",
    )
    return data


def vector(data, n=3):
    return [number(x, "坐标", -1e6, 1e6) for x in array(data, "坐标", n, n)]


def rows(data, schema, least=1, most=200, key=None):
    names = set(schema.split())
    seen = set()
    for index, item in enumerate(array(data, "数据行", least, most), 1):
        check(
            type(item) is dict and set(item) == names,
            f"第 {index} 行只接受字段 {schema}",
        )
        if key:
            val = text(item[key], key)
            check(val not in seen, f"第 {index} 行 {key} 重复")
            seen.add(val)
    return data


def graph(nodes, parents):
    """Stable topological order; unknown references and cycles both fail closed."""
    pending = {x: set(parents[x]) for x in nodes}
    check(all(p <= pending.keys() for p in pending.values()), "存在未登记的引用")
    answer = []
    while pending:
        ready = [x for x, v in pending.items() if not v]
        check(ready, "依赖关系包含循环")
        for x in ready:
            answer.append(x)
            del pending[x]
        for rest in pending.values():
            rest.difference_update(ready)
    return answer


def worksheet(columns, data):
    def safe(item):
        if type(item) is str and item.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + item
        return item

    f = io.StringIO(newline="")
    writer = csv.writer(f)
    writer.writerow(columns)
    for row in data:
        writer.writerow([safe(v) for v in row])
    return f.getvalue().encode("utf-8-sig")


def frozen(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
    ).encode()


def svg(view, content):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="' + view + '" '
        'font-family="system-ui, sans-serif" fill="#14334d">' + content + "</svg>"
    ).encode()
