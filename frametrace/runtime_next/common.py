"""Shared limits for offline, path-free runtime previews."""

from __future__ import annotations

import re

from ..pipeline_registry.guard import need


def fields(obj, required, optional=()):
    need(
        type(obj) is dict
        and set(required.split())
        <= obj.keys()
        <= set(required.split()) | set(optional),
        "字段缺失或未登记",
    )
    return obj


def vector(value, limit, minimum=0):
    need(type(value) is list and minimum <= len(value) <= limit, "清单类型或长度错误")
    return value


def number(value, minimum=0, maximum=10**9):
    need(type(value) is int and minimum <= value <= maximum, "整数超出范围")
    return value


def name(value):
    need(
        type(value) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,47}", value),
        "请使用短编号",
    )
    return value


def flag(value):
    need(type(value) is bool, "开关类型错误")
    return value


def outcome(scope, issues=(), **data):
    return dict(
        scope=scope,
        state="blocked" if issues else "review",
        issues=list(issues),
        independent_acceptance=False,
        dispatched=False,
        **data,
    )
