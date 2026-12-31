"""Steady-state slurry demonstration. Rates are kg/s; solids_pct is wt% of slurry.

The caller attests that every stream crosses one control boundary, with no
accumulation or phase change. This cannot infer a missing stream or validate
meter accuracy, ore grade, or plant operation.
"""

import re
import unicodedata
from datetime import datetime
from decimal import Context, Decimal, Inexact, localcontext

_FIELDS = {
    "id",
    "direction",
    "kg_s",
    "solids_pct",
    "source",
    "start",
    "end",
    "condition",
}
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?"
    r"(?:Z|[+-](?:(?:0[0-9]|1[0-3]):[0-5][0-9]|14:00))"
)
_DECIMAL = re.compile(r"(?:0|[1-9][0-9]{0,9})(?:\.[0-9]{1,9})?")


def example():
    """An explicitly synthetic worksheet, independent on each call."""
    return {
        "streams": [
            {
                "id": name,
                "direction": direction,
                "kg_s": rate,
                "solids_pct": pct,
                "source": f"教学表 A 第 {i} 行",
                "condition": "教学示例 A",
                "start": "2026-01-01T08:00:00+08:00",
                "end": "2026-01-01T08:10:00+08:00",
            }
            for i, (name, direction, rate, pct) in enumerate(
                (
                    ("feed", "in", 100, 40),
                    ("under", "out", 40, 70),
                    ("over", "out", 60, 20),
                ),
                1,
            )
        ],
        "tolerance_kg_s": "0.01",
        "steady": True,
    }


def _string(value):
    s = format(value, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def _quantity(value, key):
    # Use strings at JSON boundaries for exact source digits. Accept legacy
    # JSON numbers without routing exact strings through a binary float.
    if type(value) is float:
        value = format(Decimal(str(value)), "f")
    elif type(value) is int:
        value = str(value) if 0 <= value <= 10**9 else ""
    if type(value) is not str or not _DECIMAL.fullmatch(value):
        raise ValueError(f"{key} 需要非负十进制数，至多 9 位小数")
    number = Decimal(value)
    if key == "solids_pct" and number > 100:
        raise ValueError("solids_pct 固体质量百分比须在 0 到 100 之间")
    if number > 10**9 or (key == "kg_s" and not number):
        raise ValueError(f"{key} 超出范围，流量须为正数，流量和容差上限为 10⁹ kg/s")
    return number


def _instant(value, key):
    if (
        type(value) is str
        and _TIMESTAMP.fullmatch(value)
        and not value.endswith("-00:00")
    ):
        try:
            return datetime.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError(f"{key} 需要有效的带时区计量时间，如 2026-01-01T08:00:00+08:00")


def _text(value, key, size):
    if not (
        type(value) is str
        and 1 <= len(value) <= size
        and value.isprintable()
        and value.strip() == value
    ):
        raise ValueError(f"{key} 需要 1–{size} 字的单行文本，不留首尾空格")
    return value


def _unique(value, seen, key):
    ref = " ".join(unicodedata.normalize("NFKC", value).casefold().split())
    if ref in seen:
        raise ValueError(f"{key} 已用于第 {seen[ref]} 行，请排查重复计量")
    seen[ref] = len(seen) + 1


def _validate(streams):
    """Check the complete measurement boundary before doing arithmetic."""
    if type(streams) is not list or not 2 <= len(streams) <= 300:
        raise ValueError("流股表应为 2–300 行")
    ids, sources, directions = {}, {}, set()
    parsed = []
    for i, row in enumerate(streams, 1):
        try:
            if type(row) is not dict:
                raise ValueError("流股必须是对象")
            missing = _FIELDS.difference(row)
            if missing:
                raise ValueError("缺少 " + "、".join(sorted(missing)))
            if set(row) != _FIELDS:
                raise ValueError("含未声明字段，限用 kg_s 和 solids_pct 计量")
            name = _text(row["id"], "id", 64)
            if not re.fullmatch(r"\w[\w-]*", name):
                raise ValueError("id 请用字母、汉字、数字、下划线或非开头的连字符")
            _unique(name, ids, "id")
            _unique(_text(row["source"], "source", 120), sources, "source")
            if row["direction"] not in ("in", "out"):
                raise ValueError("direction 仅允许入口 in 或出口 out")
            directions.add(row["direction"])
            start = _instant(row["start"], "start")
            end = _instant(row["end"], "end")
            if start >= end:
                raise ValueError("计量时间窗终点须晚于起点")
            condition = _text(row["condition"], "condition", 64)
            if i == 1:
                window = start, end
                first_condition = condition
            elif window != (start, end):
                raise ValueError("计量时间窗与第 1 行不一致")
            elif first_condition != condition:
                raise ValueError("工况与第 1 行不一致")
            parsed.append(
                (
                    row,
                    _quantity(row["kg_s"], "kg_s"),
                    _quantity(row["solids_pct"], "solids_pct"),
                )
            )
        except ValueError as exc:
            raise ValueError(f"第 {i} 行 · {exc}") from exc
    if len(directions) != 2:
        raise ValueError("至少应有一个入口和一个出口")
    return parsed, window, first_condition


def calculate(d):
    """Validate, then measure signed inlet minus outlet residuals per phase."""
    if type(d) is not dict or set(d) != {"steady", "streams", "tolerance_kg_s"}:
        raise ValueError("须且仅须提供 streams、tolerance_kg_s 与 steady")
    if d["steady"] is not True:
        raise ValueError("须先确认稳态、无积累、无相变，再核对固液收支")
    limit = _quantity(d["tolerance_kg_s"], "tolerance_kg_s")
    streams, (start, end), condition = _validate(d["streams"])
    duration = end - start
    seconds = duration.days * 86400 + duration.seconds
    rows = []
    totals = {}
    # At most 12 integer places for summed rates, 12 for elapsed seconds
    # and 20 fractional places for rate × concentration ÷ 100. Isolate the
    # context from any host application and never round to pass tolerance.
    with localcontext(Context(prec=50, traps=[Inexact])):
        rates = {
            k: {"in": Decimal(0), "out": Decimal(0)}
            for k in ("total", "solid", "liquid")
        }
        for row, total, percent in streams:
            solid = total * percent / 100
            detail = {**row, "solids_pct": _string(percent)}
            for phase, rate in (
                ("total", total),
                ("solid", solid),
                ("liquid", total - solid),
            ):
                rates[phase][row["direction"]] += rate
                detail["kg_s" if phase == "total" else f"{phase}_kg_s"] = _string(rate)
                detail[f"{phase}_kg"] = _string(rate * seconds)
            rows.append(detail)
        for phase, amounts in rates.items():
            residual = amounts["in"] - amounts["out"]
            amounts["residual"] = residual
            totals[phase] = {
                **{key: _string(rate) for key, rate in amounts.items()},
                **{
                    f"{key}_kg": _string(rate * seconds)
                    for key, rate in amounts.items()
                },
                "ok": abs(residual) <= limit,
            }
    return {
        "ok": all(item["ok"] for item in totals.values()),
        "rows": rows,
        "totals": totals,
        "tolerance_kg_s": _string(limit),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "seconds": str(seconds),
        "condition": condition,
    }
