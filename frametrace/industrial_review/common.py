"""Shared strict, bounded review inputs. Internal coordinates use mm or explicit SI."""

import hashlib
import json
import math
from fractions import Fraction

from ..advisor.plant import _id as ident
from ..advisor.plant import _int as integer
from ..advisor.plant import _items as items
from ..advisor.plant import _need as need
from ..advisor.plant import _num as number
from ..advisor.plant import _vector as vector

__all__ = ["ident", "integer", "items", "need", "number", "vector"]


def fields(obj, keys):
    need(type(obj) is dict and set(obj) == set(keys.split()), "参数须与示例字段一致")
    return obj


def ratio(x, lo=0, hi=1_000_000):
    return Fraction(str(number(x, lo, hi)))


def digest(obj):
    raw = json.dumps(
        obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(raw).hexdigest()


def outcome(issues, *, uncertain=False, **payload):
    return dict(
        state="unresolved" if uncertain else "blocked" if issues else "review",
        ok=not (issues or uncertain),
        issues=issues,
        manufacturing_approved=False,
        independent_acceptance=False,
        **payload,
    )


def unit(v):
    norm = math.hypot(*v)
    need(norm > 1e-10, "轴向或视线向量为零")
    return [x / norm for x in v]


def distance_to_segment(p, a, b):
    u = [x - y for x, y in zip(b, a)]
    den = sum(x * x for x in u)
    t = (
        0
        if not den
        else max(0, min(1, sum((x - y) * z for x, y, z in zip(p, a, u)) / den))
    )
    return math.dist(p, [x + y * t for x, y in zip(a, u)])
