"""Local operational worksheets 351–400. No writes to the source project."""

from .base import Task


def features() -> list[Task]:
    from . import ops_audit, ops_eval, ops_panel, ops_process, ops_render

    return [
        *ops_eval.features(),
        *ops_process.features(),
        *ops_panel.features(),
        *ops_render.features(),
        *ops_audit.features(),
    ]
