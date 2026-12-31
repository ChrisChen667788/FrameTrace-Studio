"""Edit, camera, process graphics, localization and media workbench."""

from . import studio_camera, studio_edit, studio_language, studio_media, studio_motion
from .base import Task


def features() -> list[Task]:
    return [
        t
        for g in (
            studio_edit,
            studio_camera,
            studio_motion,
            studio_language,
            studio_media,
        )
        for t in g.features()
    ]
