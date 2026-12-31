"""251–300. Local geometry, inspection and plant worksheets."""

from .base import Task


def features() -> list[Task]:
    from . import plant_energy, plant_fit, plant_mill, plant_parts, plant_transfer

    return [
        *plant_parts.features(),
        *plant_fit.features(),
        *plant_mill.features(),
        *plant_energy.features(),
        *plant_transfer.features(),
    ]
