"""401–450. Nominal CAD, inspection, mineral and plant calculations."""

from .base import Task


def features() -> list[Task]:
    from . import plant_cad, plant_drawing, plant_heat, plant_mill, plant_service

    return [
        *plant_cad.features(),
        *plant_drawing.features(),
        *plant_mill.features(),
        *plant_heat.features(),
        *plant_service.features(),
    ]
