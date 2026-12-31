"""Inspectable engineering worksheets. Charts compare one quantity per view."""

from math import isclose
from xml.sax.saxutils import escape

from ..production_lab.industry_common import check, frozen, number, worksheet
from ..production_plus.studio_motion import MID, SEA, box, line, text
from .base import Result


def nonneg(x):
    return number(x, "非负值", 0)


def pct(x):
    return number(x, "百分率", 0, 100) / 100


def fraction(x):
    p = pct(x)
    check(p >= 1e-10, "比例至少为 0.00000001%")
    return p


def equal(a, b):
    return isclose(a, b, abs_tol=1e-9, rel_tol=1e-10)


def sheet(stem, title, summary, data, note, headers, rows, *, bars=None, shape=None):
    """Tabulate every row; figures are deliberately independent from the CSV view."""
    files = {f"{stem}.csv": worksheet(headers, rows), f"{stem}.json": frozen(data)}
    if bars:
        unit, pairs = bars
        low = min(0, min(value for _, value in pairs))
        high = max(0, max(value for _, value in pairs))
        span = high - low or 1
        origin = 327 - (low / span) * 650
        body = line(origin, 144, origin, 619)
        check(1 <= len(pairs) <= 6, "单图仅支持 1 至 6 个量")
        for i, (label, value) in enumerate(pairs):
            y = 144 + (i + 0.5) * 475 / len(pairs)
            body += text(68, y + 8, label, 21, MID, "start")
            if value:
                body += box(
                    min(origin, origin + (value / span) * 650),
                    y - 15,
                    abs((value / span) * 650),
                    30,
                    SEA if value > 0 else "#F8BC68",
                )
            body += text(1200, y + 9, f"{value:.6g}", 25, anchor="end")
        files[stem + ".svg"] = panel(title, unit, body)
    if shape:
        graphic, dxf = shape
        files[stem + ".svg"] = panel(title, "单位 mm · 示意", graphic)
        files[stem + ".dxf"] = dxf
    return Result(summary, data, [note], files)


def panel(title, unit, body):
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720" font-family="sans-serif">'
        + box(0, 0, 1280, 720, "#081C33", r=0)
        + box(54, 45, 7, 37, SEA, r=3)
        + text(82, 76, title, 34, anchor="start")
        + text(1220, 74, unit, 21, MID, "end")
        + line(54, 112, 1226, 112)
        + body
        + line(54, 646, 1226, 646)
        + f'<text x="64" y="686" fill="{MID}" font-size="20">{escape("根据本次输入复算 · 仅供说明与复核")}</text></svg>'
    ).encode()
