"""Verify a read-only prefix of the current Cycles job. Choose a fresh report location."""

import argparse
from pathlib import Path

from frametrace.cg_proof import audit
from frametrace.cg_render import checked_volume, read
from frametrace.fusion import LENGTH
from tools.cg_pickups import require_finished


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("queue", "project", "dest"):
        p.add_argument(arg, type=Path)
    p.add_argument("--end", type=int)
    p.add_argument("--proxy", action="store_true")
    p.add_argument(
        "--complete", action="store_true", help="只接收已完成且母版摘要一致的全片"
    )
    a = p.parse_args()
    root = checked_volume()
    if root and (
        root / "projects" not in a.dest.resolve().parents
        or root / "projects" not in a.project.resolve().parents
        or root / "render" not in a.queue.resolve().parents
    ):
        p.error("需要项目盘上的任务和新报告目录")
    if a.complete:
        if a.end not in (None, LENGTH):
            p.error("全片复核不能截短")
        a.end = LENGTH
        require_finished(a.queue, read(a.queue / "plan.json"), LENGTH)
    report = audit(a.queue, a.project, a.dest, a.end, a.proxy)
    print(report["metrics"], report["shots"])


if __name__ == "__main__":
    main()
