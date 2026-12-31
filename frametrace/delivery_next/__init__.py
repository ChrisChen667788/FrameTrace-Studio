"""Data-only delivery examples. No external calls or publication."""

from __future__ import annotations

from ..pipeline_registry.guard import clean, need
from . import gate, lineage, pack

_HANDLERS = {97: pack.package, 98: pack.derive, 99: lineage.review, 100: gate.inspect}


def examples() -> dict[int, dict]:
    return {
        97: pack.sample(),
        98: {
            "source": pack.sample(),
            "destinations": ["courseA", "courseB"],
            "monitors": 1,
        },
        99: lineage.sample(),
        100: gate.sample(),
    }


def run(n: int, data: dict) -> dict:
    need(
        type(n) is int and n in _HANDLERS and type(data) is dict, "请检查交付工序与对象"
    )
    clean(data, 512 * 1024)
    try:
        if n == 97 and "score_rights" in data:
            from ..score.proof import manifest

            return manifest(data)
        return _HANDLERS[n](data)
    except (KeyError, TypeError, IndexError, OverflowError, AttributeError):
        raise ValueError("请检查交付输入结构和关联编号") from None
