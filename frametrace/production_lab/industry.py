"""Entry point for the local, parameter-driven industrial production tools."""

from .core import Feature


def features() -> list[Feature]:
    from . import (
        industry_assembly,
        industry_mine,
        industry_parts,
        industry_power,
        industry_specs,
    )

    return [
        *industry_specs.features(),
        *industry_parts.features(),
        *industry_assembly.features(),
        *industry_mine.features(),
        *industry_power.features(),
    ]
