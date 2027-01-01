"""Compare the producer and reviewer of an existing Cycles job. Never execute either driver."""

import argparse
import json
from pathlib import Path

from frametrace.cg_proof import plan_for
from frametrace.cg_render import DRIVER, PRESETS, digest, read
from frametrace.fusion import reuse_cycles_cache, sha


def driver_digest(path):
    if (
        path.name != "blender_cg_strip.py"
        or not path.is_file()
        or path.resolve() != path
        or not 0 < path.stat().st_size < 2**20
    ):
        raise ValueError("需要现存工作树的原生渲染脚本绝对路径")
    return sha(path)


def compare(queue, project, producer):
    """Validate the preserved plan and record cache-sensitive ranges, not actual defect frames."""
    plan = plan_for(queue, project)
    if (
        set(plan)
        != {
            "schema",
            "job",
            "blend",
            "map",
            "physics",
            "driver",
            "fps",
            "ranges",
            "width",
            "spp",
            "preset",
        }
        or type(plan["schema"]) is not int
        or plan["schema"] != 1
    ):
        raise ValueError("未知来源协议")
    for key in ("width", "fps", "spp"):
        if type(plan[key]) is not int:
            raise ValueError("渲染参数类型错误")
    if PRESETS[plan["preset"]] != (plan["width"], plan["spp"]):
        raise ValueError("采样和精度档不匹配")
    if any(type(v) is not int for row in plan["ranges"] for v in row):
        raise ValueError("分段帧号须为整数")
    old = driver_digest(producer)
    current = driver_digest(DRIVER)
    if old != plan["driver"]:
        raise ValueError("提供的生产脚本与队列不一致，禁止当作原脚本复开")
    suspect = [
        [a, b] for a, b in plan["ranges"] if not reuse_cycles_cache(range(a, b + 1))
    ]
    replay = {k: v for k, v in plan.items() if k != "job"}
    replay["driver"] = current
    if (
        plan != read(queue / "plan.json")
        or old != driver_digest(producer)
        or current != driver_digest(DRIVER)
    ):
        raise ValueError("核验期间生产计划或脚本变化")
    return {
        "job": plan["job"],
        "producer": old,
        "reviewer": current,
        "same_driver": current == old,
        "reviewer_recipe": digest(replay),
        "assets": {key: plan[key] for key in ("blend", "map", "physics")},
        "mixed_shutter_ranges": suspect,
        "scope": "input identity and planned ranges only",
        "runtime_verified": False,
        "signed_off": False,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("queue", type=Path)
    cli.add_argument("project", type=Path)
    cli.add_argument("--producer", required=True, type=Path)
    args = cli.parse_args()
    try:
        report = compare(args.queue, args.project, args.producer)
    except (ValueError, KeyError, TypeError, OSError) as error:
        cli.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
