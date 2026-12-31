"""Local industrial and editing workshop. Imports neither cloud nor render workers."""

from functools import lru_cache
from pathlib import Path

from .. import production_plus
from ..production_lab import core
from .base import Task
from .briefs import SCENES, build


@lru_cache(maxsize=1)
def registry() -> dict[int, Task]:
    from . import ops, plant, studio

    rows = sorted(
        (*plant.features(), *studio.features(), *ops.features()), key=lambda t: t.step
    )
    if [t.step for t in rows] != list(range(401, 551)):
        raise RuntimeError("工坊目录编号不连续或重复")
    names = {
        t.title for cat in (core, production_plus) for t in cat.registry().values()
    }
    for row in rows:
        if (
            not isinstance(row, Task)
            or row.title in names
            or not all(
                (
                    row.title,
                    row.goal,
                    row.fields,
                    row.acceptance,
                    row.negative,
                    callable(row.run),
                )
            )
        ):
            raise RuntimeError(f"请核对第 {row.step} 项 {row.title}")
        core.validate(row, row.example)
        names.add(row.title)
    return {row.step: row for row in rows}


@lru_cache(maxsize=1)
def revision():
    here = Path(__file__).parent
    code = {p.name: core.sha(p.read_bytes()) for p in sorted(here.glob("*.py"))}
    return core.sha(
        core.encode(
            [
                production_plus.revision(),
                code,
                [t.describe() for t in registry().values()],
            ],
            24 * core.MIB,
        )
    )


def feature(step):
    if type(step) is not int or step not in registry():
        raise ValueError("请填写 401 至 550 的工坊编号")
    return registry()[step]


def execute(task, inputs):
    if task is not feature(task.step):
        raise ValueError("请使用工坊当前目录")
    # Materialize the same input that is reopened from the archive. A reordered
    # JSON object must not change a downstream edit-list attachment.
    core.validate(task, inputs)
    canonical = core.parse(core.encode(inputs, core.INPUT_LIMIT))
    result, files = core.execute(task, canonical)
    if task.step == 461:
        camera = feature(470)
        params = camera.example | {
            key: result["data"][key] for key in ("positions", "fps")
        }
        if all(abs(x) <= 1e5 for point in params["positions"] for x in point):
            exchange, assets = core.execute(camera, params)
            result["warnings"] += exchange["warnings"]
            result["data"]["camera_fov_deg"] = params["fov"]
            files = {**files, **assets, "camera-input.json": core.encode(params)}
            result["files"] = core.checked_files(files)
        else:
            result["warnings"].append("轨迹越出相机交接范围，未导出 glTF。")
    if task.step in SCENES:
        extras = build(
            task.step, result["data"], result["input_sha256"], inputs == task.example
        )
        if set(extras) & set(files):
            raise ValueError("讲解附件重名")
        files = {**files, **extras}
        result["files"] = core.checked_files(files)
    del result["result_sha256"]
    result["catalog"] = revision()
    result["result_sha256"] = core.sha(core.encode(result))
    # Return the actual wire representation, including nested CAD coordinates.
    limit = core.DATA_LIMIT + 256
    return core.parse(core.encode(result, limit), limit), files
