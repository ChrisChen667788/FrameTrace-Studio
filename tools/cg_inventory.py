"""Read native+tagged EXR pairs. A transport chart, monitor image or low-spp test cannot fill a shot."""

import argparse
import json
import shutil
from pathlib import Path

from frametrace.cg_negative import budget
from frametrace.cg_proof import plan_for
from frametrace.cg_reel import bound, exclusive_file
from frametrace.cg_render import RESERVE, checked_volume, digest, read
from frametrace.fusion import CUTS, LENGTH, sha, shutter_for
from tools.cg_grade import verify


def gaps(frames, step=24):
    if type(step) != int or not 1 <= step <= 240:
        raise ValueError("无效分片长度")
    missing = []
    for f in range(1, LENGTH + 1):
        if f in frames:
            continue
        if (
            missing
            and missing[-1][1] == f - 1
            and f not in CUTS
            and f - missing[-1][0] < step
        ):
            missing[-1][1] = f
        else:
            missing.append([f, f])
    return missing


def classify(task, record, driver):
    if any(record[k] != task[k] for k in ("blend", "physics", "map")):
        raise ValueError("底片来自不同工程或缓存")
    if record["driver"] != driver:
        raise ValueError("采集脚本版本不同，需要独立复核")
    return (
        record["width"],
        record["height"],
        record["samples"],
        record["denoise"],
    ) == (3840, 2160, task["spp"], True)


def inventory(cfg, folders, profile):
    root, device = bound(profile)
    driver = sha(Path(__file__).with_name("blender_cg_archive.py"))
    coverage = {}
    rejected = []
    pixels = set()
    copies = set()
    for folder in folders:
        if (
            folder.parent != root
            or folder.resolve(strict=True) != folder
            or folder in copies
        ):
            raise ValueError("重复目录或目标盘错误")
        copies.add(folder)
        for child in ("native", "archive"):
            sub = folder / child
            if sub.is_symlink() or not sub.is_dir() or sub.stat().st_dev != device:
                raise ValueError("归档目录缺失或不在当前盘")
        job = read(folder / "native/input.json")
        qualified = classify(cfg, job, driver)
        info = verify(folder)
        if info["sequence"]["source"] != job["id"]:
            raise ValueError("来源异常")
        for row in info["native"]:
            n = row["frame"]
            src = read(folder / f"native/{n:04}.json")
            if abs(src["shutter"] - shutter_for(n)) > 1e-5 or (
                src["persistent"]
                and job["last"] > job["first"]
                and (n in CUTS or n + 1 in CUTS)
            ):
                raise ValueError("切点快门或缓存隔离不合规")
            if not qualified:
                rejected.append(
                    {
                        "frame": n,
                        "samples": job["samples"],
                        "denoise": job["denoise"],
                        "width": job["width"],
                        "sha": row["sha256"],
                    }
                )
                continue
            if n in coverage or row["pixel"] in pixels:
                raise ValueError("正式底片存在重号或重复像素，需人工选版")
            coverage[n] = {
                "frame": n,
                "native": row["native"],
                "archive": row["sha256"],
                "pixel": row["pixel"],
                "job": job["id"],
            }
            pixels.add(row["pixel"])
    if bound(profile) != (root, device):
        raise OSError("运行中换卷")
    ordered = [coverage[i] for i in sorted(coverage)]
    missing = gaps(coverage)
    free = shutil.disk_usage(root).free
    count = LENGTH - len(ordered)
    required = (
        2 * budget(3840, 2160, count, free)["required_free_bytes"] - RESERVE
        if count
        else 0
    )
    return {
        "schema": "ft.linear-inventory.1",
        "job": cfg["job"],
        "capture": driver,
        "spp": cfg["spp"],
        "denoise": True,
        "qualified": len(ordered),
        "excluded": rejected,
        "frames": ordered,
        "timeline": digest(ordered),
        "shots": [
            {"start": n, "covered": sum(i in coverage for i in range(n, n + 240))}
            for n in CUTS
        ],
        "missing": count,
        "ranges": missing,
        "additional_free_required": required,
        "free_now": free,
        "fits": required <= free,
        "signed_off": False,
        "complete": not missing,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("queue", "project", "profile", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("folders", nargs="*", type=Path)
    a = p.parse_args()
    home = checked_volume()
    if (
        not home
        or a.queue.parent != home / "render"
        or a.queue.resolve() != a.queue
        or any(
            home / "projects" not in x.parents or x.resolve() != x
            for x in (a.project, a.profile, a.out)
        )
    ):
        raise ValueError("需使用工作盘工程")
    cfg = plan_for(a.queue, a.project)
    result = inventory(cfg, a.folders, a.profile)
    exclusive_file(a.out, json.dumps(result, allow_nan=False).encode())
    print(
        "verified",
        result["qualified"],
        "excluded",
        len(result["excluded"]),
        "missing",
        result["missing"],
        "ranges",
        len(result["ranges"]),
    )


if __name__ == "__main__":
    main()
