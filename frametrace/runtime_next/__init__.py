"""Local preflight of project branches and runtime state. No service calls."""

from __future__ import annotations

from copy import deepcopy

from ..pipeline_registry.guard import clean, need
from . import binding, graph, ledger, media, privacy, route

_HANDLERS = {
    71: binding.context,
    72: binding.snapshot,
    73: binding.pages,
    74: media.render,
    75: route.route,
    76: graph.graph,
    77: graph.replay,
    78: ledger.ledger,
    79: privacy.diagnostics,
    80: privacy.expire,
}


def examples() -> dict[int, dict]:
    data = binding.examples()
    data[74] = {
        "plan": deepcopy(data[72]),
        "attachment": deepcopy(data[73]) | {"mode": "local"},
        "volume": "studio",
        "mounted": True,
        "free": 2097152,
        "codec": True,
        "samples": [22, 45, 69, 64, 81],
        "series": "solid",
    }
    data[75] = route.example()
    data.update(graph.examples())
    data[78] = ledger.example()
    data.update(privacy.examples())
    return data


def run(n: int, data: dict) -> dict:
    need(type(n) is int and n in _HANDLERS and type(data) is dict, "请检查工序与对象")
    clean(data, 512 * 1024)
    try:
        return _HANDLERS[n](data)
    except (KeyError, TypeError, IndexError, OverflowError, AttributeError):
        raise ValueError("请检查输入结构和关联编号") from None
