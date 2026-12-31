"""Production extension. The 101–250 registry and its worksheet remain immutable."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from ..production_lab import core
from ..production_lab.integrity import embedded_keys
from .base import Task


@lru_cache(maxsize=1)
def registry() -> dict[int, Task]:
    from . import ops, plant, studio

    tools = sorted(
        [*plant.features(), *studio.features(), *ops.features()], key=lambda f: f.step
    )
    if [t.step for t in tools] != list(range(251, 401)):
        raise RuntimeError("制作扩展目录编号缺失或重复")
    names = {t.title for t in core.registry().values()}
    for t in tools:
        if not (
            isinstance(t, Task)
            and t.title
            and t.title not in names
            and t.goal
            and t.fields
            and callable(t.run)
            and t.acceptance
            and t.negative
        ):
            raise RuntimeError(f"请核对第 {t.step} 项工具定义 {t.title}")
        core.validate(t, t.example)
        names.add(t.title)
    return {t.step: t for t in tools}


@lru_cache(maxsize=1)
def revision():
    here = Path(__file__).parent
    modules = [
        *here.glob("*.py"),
        here.parent / "cad.py",
        here.parent / "studio_ops" / "v204.py",
        here.parent / "art_review" / "scene.py",
    ]
    code = {
        p.relative_to(here.parent).as_posix(): core.sha(p.read_bytes())
        for p in sorted(modules)
    }
    return core.sha(
        core.encode(
            [core.revision(), code, [t.describe() for t in registry().values()]],
            24 * core.MIB,
        )
    )


def feature(step):
    if type(step) is not int or step not in registry():
        raise ValueError("扩展任务编号应为 251 至 400")
    return registry()[step]


def execute(item, inputs):
    if item is not feature(item.step):
        raise ValueError("请使用当前工具目录")
    report, files = core.execute(item, inputs)
    report.pop("result_sha256")
    report["catalog"] = revision()
    report["result_sha256"] = core.sha(core.encode(report))
    return report, files


# Preserve the existing catalogue API.
media_keys = embedded_keys
