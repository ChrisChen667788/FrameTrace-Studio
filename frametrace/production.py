"""Field and result primitives for first-party local tools."""

import json, re, math, hashlib
from datetime import date, datetime, timezone
from pathlib import Path
from .workbench import valid as need, compact
from .package import digest


def field(k, l, t, d, **opts):
    return dict(key=k, label=l, type=t, default=d, **opts)


def text(k, l, d="", **kw):
    return field(k, l, "text", d, **kw)


def area(k, l, d="", **kw):
    return field(k, l, "textarea", d, **kw)


def num(k, l, d, lo=0, hi=100000, **kw):
    return field(k, l, "number", d, min=lo, max=hi, **kw)


def option(k, l, *values):
    return field(k, l, "select", values[0], options=list(values))


def toggle(k, l, d=False):
    return field(k, l, "bool", d)


def upload(k, l, accept, required=True):
    return field(k, l, "file", None, accept=accept, required=required)


def grid(k, l, d, **kw):
    return field(k, l, "json", d, **kw)


def spec(title, hint, *fields, kind="all"):
    return dict(title=title, hint=hint, fields=list(fields), kind=kind)


def expect(x, limit=200):
    need(
        isinstance(x, str) and 0 < len(x.strip()) <= limit and "\x00" not in x,
        "请填写有效文本，最多 " + str(limit) + " 字",
    )
    return x.strip()


def seq(x, limit=200):
    need(type(x) == list and 0 < len(x) <= limit, "请提交 1 至 " + str(limit) + " 项")
    return x


def real(x, lo=-1e9, hi=1e9):
    need(type(x) in (int, float) and lo <= x <= hi and math.isfinite(x), "数值超出范围")
    return x


def result(summary, rows=None, warnings=None, **data):
    return dict(summary=summary, rows=rows or [], warnings=warnings or [], data=data)


def dump(ctx, name, o):
    (ctx.out / name).write_text(
        json.dumps(o, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf8"
    )


def iso(s):
    t = datetime.fromisoformat(s)
    need(t.tzinfo is not None, "日期须带时区")
    return t.astimezone(timezone.utc)


def fingerprint(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()


def defaults(spec):
    return {f["key"]: f["default"] for f in spec["fields"]}
