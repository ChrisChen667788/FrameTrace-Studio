"""Evidence, service operations and delivery diagnostics. No cloud client."""

from .base import Task


def features() -> list[Task]:
    from . import ops_capacity, ops_change, ops_corpus, ops_creative, ops_service

    return [
        *ops_corpus.features(),
        *ops_service.features(),
        *ops_creative.features(),
        *ops_capacity.features(),
        *ops_change.features(),
    ]
