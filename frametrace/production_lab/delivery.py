"""Local, non-authoritative delivery workflows for plans 201–250."""

from .core import Feature


def features() -> list[Feature]:
    from . import (
        delivery_jobs,
        delivery_metrics,
        delivery_ops,
        delivery_panel,
        delivery_trace,
    )

    return [
        *delivery_metrics.features(),
        *delivery_ops.features(),
        *delivery_panel.features(),
        *delivery_jobs.features(),
        *delivery_trace.features(),
    ]
